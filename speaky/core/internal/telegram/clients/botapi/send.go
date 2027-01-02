package botapi

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type Sender struct {
	http     http.Client
	botID    entity.BotID
	endpoint string
	miniApp  string
}

func NewSender(token, miniApp string, timeout time.Duration, transport http.RoundTripper) (*Sender, error) {
	prefix, _, _ := strings.Cut(token, ":")
	id, err := strconv.ParseInt(prefix, 10, 64)
	if err != nil || !tokenFormat.MatchString(token) || timeout <= 0 {
		return nil, errors.New("invalid TELEGRAM_BOT_TOKEN or TELEGRAM_SEND_TIMEOUT")
	}
	if miniApp != "" {
		u, err := url.Parse(miniApp)
		if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" {
			return nil, errors.New("invalid TELEGRAM_MINI_APP_URL")
		}
	}
	if transport == nil {
		protocols := new(http.Protocols)
		protocols.SetHTTP1(true)
		transport = &http.Transport{Protocols: protocols, DisableKeepAlives: true}
	}
	return &Sender{miniApp: miniApp, botID: entity.BotID(id), endpoint: "https://api.telegram.org/bot" + token + "/", http: http.Client{
		Timeout: timeout, Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}, nil
}

func (s *Sender) BotID() entity.BotID { return s.botID }

func (s *Sender) Typing(ctx context.Context, chat entity.ChatID) {
	body, err := json.Marshal(dto.ChatAction{Chat: chat, Action: "typing"})
	if err != nil {
		return
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, s.endpoint+"sendChatAction", bytes.NewReader(body))
	if err != nil {
		return
	}
	req.Header.Set("Content-Type", "application/json")
	if resp, err := s.http.Do(req); err == nil {
		_ = resp.Body.Close()
	}
}

func (s *Sender) Send(ctx context.Context, d entity.Delivery) entity.Result {
	unknown := entity.Result{Outcome: entity.Unknown}
	msg := dto.SendMessage{Chat: d.ChatID, Text: d.Text}
	if s.miniApp != "" && d.TrialLessonID != "" {
		button := dto.Button{Text: "Подключиться к уроку", WebApp: dto.WebApp{URL: s.miniApp + "?lesson_id=" + url.QueryEscape(d.TrialLessonID)}}
		msg.ReplyMarkup = &dto.Keyboard{Rows: [][]dto.Button{{button}}}
	}
	body, err := json.Marshal(msg)
	if err != nil {
		return entity.Result{Outcome: entity.Failed}
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, s.endpoint+"sendMessage", bytes.NewReader(body))
	if err != nil {
		return entity.Result{Outcome: entity.Failed}
	}
	req.GetBody = nil
	req.Header.Set("Content-Type", "application/json")
	resp, err := s.http.Do(req)
	if err != nil {
		return unknown
	}
	defer func() { _ = resp.Body.Close() }()
	var reply dto.SendMessageResponse
	dec := json.NewDecoder(resp.Body)
	if dec.Decode(&reply) != nil || dec.Decode(new(any)) != io.EOF || reply.OK == nil {
		return unknown
	}
	if !*reply.OK && reply.ErrorCode >= 400 && reply.ErrorCode < 500 {
		return entity.Result{Outcome: entity.Failed}
	}
	if *reply.OK && resp.StatusCode == http.StatusOK && reply.Result.ID > 0 && reply.Result.Chat.ID == d.ChatID {
		return entity.Result{Outcome: entity.Accepted, ExternalID: strconv.FormatInt(reply.Result.ID, 10)}
	}
	return unknown
}
