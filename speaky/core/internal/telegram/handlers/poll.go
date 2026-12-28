package handlers

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type Poller struct {
	client   http.Client
	endpoint string
	botID    int64
	offset   int64
	accept   func(context.Context, entity.Update) error
}

var tokenFormat = regexp.MustCompile(`^[1-9][0-9]*:[A-Za-z0-9_-]+$`)

func NewPoller(token string, timeout time.Duration, transport http.RoundTripper, accept func(context.Context, entity.Update) error) (*Poller, error) {
	prefix, _, _ := strings.Cut(token, ":")
	id, err := strconv.ParseInt(prefix, 10, 64)
	if err != nil || !tokenFormat.MatchString(token) || timeout < time.Second || timeout > (1<<63-1)/2 {
		return nil, errors.New("invalid TELEGRAM_BOT_TOKEN or TELEGRAM_POLL_TIMEOUT")
	}
	return &Poller{
		client: http.Client{
			Timeout:       2 * timeout,
			Transport:     transport,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		endpoint: fmt.Sprintf("https://api.telegram.org/bot%s/getUpdates?timeout=%d", token, timeout/time.Second),
		botID:    id,
		accept:   accept,
	}, nil
}

type update struct {
	ID      int64 `json:"update_id"`
	Message struct {
		ID   int64 `json:"message_id"`
		Chat struct {
			ID   int64
			Type string
		}
		From struct {
			ID  int64
			Bot bool `json:"is_bot"`
		}
		Text string
	}
}

func (p *Poller) Poll(ctx context.Context) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, p.endpoint+"&offset="+strconv.FormatInt(p.offset, 10), nil)
	if err != nil {
		return errors.New("invalid getUpdates request")
	}
	resp, err := p.client.Do(req)
	if err != nil {
		return errors.New("getUpdates transport failure")
	}
	defer func() { _ = resp.Body.Close() }()
	var reply struct {
		OK     bool
		Result []update
	}
	if resp.StatusCode != http.StatusOK || json.NewDecoder(resp.Body).Decode(&reply) != nil || !reply.OK {
		return errors.New("getUpdates response rejected")
	}
	// An offset acknowledges the previous poll. Telegram can restart numbering after a week of inactivity.
	p.offset = 0
	for i, raw := range reply.Result {
		if raw.ID <= 0 || i > 0 && raw.ID <= reply.Result[i-1].ID {
			return errors.New("unexpected update sequence")
		}
	}
	for _, raw := range reply.Result {
		m := raw.Message
		u := entity.Update{BotID: p.botID, UpdateID: raw.ID}
		if m.Chat.Type == "private" && m.Chat.ID > 0 && m.From.ID == m.Chat.ID && !m.From.Bot && m.ID > 0 {
			u.ChatID, u.SenderID, u.MessageID, u.Text = m.Chat.ID, m.From.ID, m.ID, m.Text
		}
		if err := p.accept(ctx, u); err != nil {
			return errors.New("telegram intake failed")
		}
		p.offset = raw.ID + 1
	}
	return nil
}
