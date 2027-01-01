package botapi

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type Sender struct {
	http     http.Client
	botID    entity.BotID
	endpoint string
}

func NewSender(token string, timeout time.Duration, transport http.RoundTripper) (*Sender, error) {
	prefix, _, _ := strings.Cut(token, ":")
	id, err := strconv.ParseInt(prefix, 10, 64)
	if err != nil || !tokenFormat.MatchString(token) || timeout <= 0 {
		return nil, errors.New("invalid TELEGRAM_BOT_TOKEN or TELEGRAM_SEND_TIMEOUT")
	}
	if transport == nil {
		// A fresh HTTP/1 connection cannot replay a send on a stale connection or HTTP/2 stream.
		protocols := new(http.Protocols)
		protocols.SetHTTP1(true)
		transport = &http.Transport{Protocols: protocols, DisableKeepAlives: true}
	}
	return &Sender{botID: entity.BotID(id), endpoint: "https://api.telegram.org/bot" + token + "/", http: http.Client{
		Timeout: timeout, Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}, nil
}

func (s *Sender) BotID() entity.BotID { return s.botID }

// Typing is best effort. Never propagate an error containing the bot URL.
func (s *Sender) Typing(ctx context.Context, chat entity.ChatID) {
	body, err := json.Marshal(struct {
		Chat   entity.ChatID `json:"chat_id"`
		Action string        `json:"action"`
	}{chat, "typing"})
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

func (s *Sender) Send(ctx context.Context, chat entity.ChatID, text string) entity.Result {
	unknown := entity.Result{Outcome: entity.Unknown}
	body, err := json.Marshal(struct {
		Chat entity.ChatID `json:"chat_id"`
		Text string        `json:"text"`
	}{chat, text})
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
	var reply struct {
		OK        *bool `json:"ok"`
		ErrorCode int   `json:"error_code"`
		Result    struct {
			ID   int64 `json:"message_id"`
			Chat struct {
				ID entity.ChatID `json:"id"`
			} `json:"chat"`
		} `json:"result"`
	}
	dec := json.NewDecoder(resp.Body)
	if dec.Decode(&reply) != nil || dec.Decode(new(any)) != io.EOF || reply.OK == nil {
		return unknown
	}
	if !*reply.OK && reply.ErrorCode >= 400 && reply.ErrorCode < 500 {
		return entity.Result{Outcome: entity.Failed}
	}
	if *reply.OK && resp.StatusCode == http.StatusOK && reply.Result.ID > 0 && reply.Result.Chat.ID == chat {
		return entity.Result{Outcome: entity.Accepted, ExternalID: strconv.FormatInt(reply.Result.ID, 10)}
	}
	return unknown
}
