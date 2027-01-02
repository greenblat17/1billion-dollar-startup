package agent

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type Client struct {
	base, token string
	http        http.Client
}

func New(base, token string, transport http.RoundTripper) (*Client, error) {
	u, err := url.Parse(base)
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		token == "" || strings.ContainsAny(token, " \r\n\t") {
		return nil, errors.New("invalid Agent voice configuration")
	}
	return &Client{
		base: strings.TrimRight(base, "/") + "/internal/agent/v1/voice-sessions", token: token,
		http: http.Client{Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }},
	}, nil
}

func (c *Client) Prepare(ctx context.Context, student students.StudentID, l entity.VoiceLesson, op entity.Attempt) (entity.Reservation, error) {
	body, err := json.Marshal(dto.Prepare{RequestID: op.RequestID, Student: student, Lesson: l.ID, Type: l.Type, Intent: op.Intent, Epoch: op.Epoch})
	if err != nil {
		return entity.Reservation{}, err
	}
	var r dto.Reservation
	if err := c.call(ctx, student, "", body, &r, http.StatusOK); err != nil {
		return entity.Reservation{}, err
	}
	if r.RequestID != op.RequestID || r.Session == "" || r.Epoch != op.Epoch ||
		r.Conversation == "" || r.Workflow == "" || r.Participant == "" || r.Room != "speaky_"+string(r.Session) {
		return entity.Reservation{}, errors.New("invalid voice reservation")
	}
	return entity.Reservation{
		Session: r.Session, Epoch: r.Epoch, Conversation: r.Conversation,
		Workflow: r.Workflow, Room: r.Room, Participant: r.Participant,
	}, nil
}

func (c *Client) Session(ctx context.Context, student students.StudentID, l entity.VoiceLesson) (*entity.Timer, error) {
	var s dto.Session
	if err := c.call(ctx, student, "/"+url.PathEscape(string(l.Session)), nil, &s, http.StatusOK); err != nil {
		return nil, err
	}
	if s.Session != l.Session || s.Lesson != l.ID || s.Conversation != l.Conversation || s.Epoch != l.Epoch ||
		s.AgentReady == nil || s.TerminationReason != nil ||
		(s.Status != "initializing" && s.Status != "connecting" && s.Status != "active") {
		return nil, entity.Stale
	}
	t := s.Timer
	if t == nil || t.ElapsedMS == nil || *t.ElapsedMS < 0 || t.Running == nil || t.AsOf.IsZero() {
		return nil, nil
	}
	if age := time.Since(t.AsOf); age < 0 || age > 3*time.Second {
		return nil, nil
	}
	return &entity.Timer{ElapsedMS: *t.ElapsedMS, Running: *t.Running, AsOf: t.AsOf.UTC()}, nil
}

func (c *Client) call(ctx context.Context, student students.StudentID, path string, body []byte, out any, expected int) error {
	method := http.MethodPost
	if body == nil {
		method = http.MethodGet
	}
	req, err := http.NewRequestWithContext(ctx, method, c.base+path, bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+c.token)
	req.Header.Set("X-Student-ID", string(student))
	req.Header.Set("X-Correlation-ID", rand.Text())
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.http.Do(req)
	if err != nil {
		return err
	}
	defer func() { _ = resp.Body.Close() }()
	switch resp.StatusCode {
	case http.StatusConflict:
		return entity.Active
	case expected:
		dec := json.NewDecoder(resp.Body)
		dec.DisallowUnknownFields()
		if err := dec.Decode(out); err == nil && dec.Decode(new(any)) == io.EOF {
			return nil
		}
	}
	return errors.New("voice request to Agent failed")
}

func (c *Client) Command(ctx context.Context, cmd dto.VoiceCommand) error {
	in := dto.Control{Lesson: cmd.Lesson, Operation: cmd.ID}
	action, status := "/control", http.StatusOK
	if cmd.Action == "user_end" {
		action, status = "/end", http.StatusAccepted
		in.Reason = cmd.Action
	} else {
		in.Action, in.Epoch = cmd.Action, cmd.Epoch
		if cmd.Action == "reset" {
			in.Deadline = cmd.Deadline
		}
	}
	body, err := json.Marshal(in)
	if err != nil {
		return err
	}
	var ack dto.CommandAck
	if err := c.call(ctx, cmd.Student, "/"+url.PathEscape(string(cmd.Session))+action, body, &ack, status); err != nil {
		return err
	}
	if ack.Operation != cmd.ID {
		return errors.New("unexpected Agent command acknowledgement")
	}
	return nil
}
