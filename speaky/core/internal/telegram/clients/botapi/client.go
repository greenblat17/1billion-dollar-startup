package botapi

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type Client struct {
	http     http.Client
	endpoint string
	botID    entity.BotID
}

var tokenFormat = regexp.MustCompile(`^[1-9][0-9]*:[A-Za-z0-9_-]+$`)

func New(token string, timeout time.Duration, transport http.RoundTripper) (*Client, error) {
	prefix, _, _ := strings.Cut(token, ":")
	id, err := strconv.ParseInt(prefix, 10, 64)
	if err != nil || !tokenFormat.MatchString(token) || timeout < time.Second || timeout > (1<<63-1)/2 {
		return nil, errors.New("invalid TELEGRAM_BOT_TOKEN or TELEGRAM_POLL_TIMEOUT")
	}
	return &Client{
		http: http.Client{
			Timeout:       2 * timeout,
			Transport:     transport,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		endpoint: fmt.Sprintf("https://api.telegram.org/bot%s/getUpdates?timeout=%d", token, timeout/time.Second),
		botID:    entity.BotID(id),
	}, nil
}

func (c *Client) GetUpdates(ctx context.Context, offset int64) ([]entity.Update, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.endpoint+"&offset="+strconv.FormatInt(offset, 10), nil)
	if err != nil {
		return nil, errors.New("invalid getUpdates request")
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, requestError("transport", err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("getUpdates: HTTP %d", resp.StatusCode)
	}
	var reply dto.GetUpdatesResponse
	if err := json.NewDecoder(resp.Body).Decode(&reply); err != nil {
		return nil, requestError("decode", err)
	}
	if !reply.OK {
		return nil, errors.New("getUpdates rejected by Telegram")
	}
	updates := make([]entity.Update, len(reply.Result))
	for i, raw := range reply.Result {
		updates[i] = raw.ForBot(c.botID)
	}
	return updates, nil
}

func requestError(stage string, err error) error {
	var network net.Error
	switch {
	case errors.Is(err, context.Canceled):
		return fmt.Errorf("getUpdates %s: %w", stage, context.Canceled)
	case errors.Is(err, context.DeadlineExceeded):
		return fmt.Errorf("getUpdates %s: %w", stage, context.DeadlineExceeded)
	case errors.As(err, &network) && network.Timeout():
		return fmt.Errorf("getUpdates %s: network timeout", stage)
	default:
		return fmt.Errorf("getUpdates %s failed (%T)", stage, err)
	}
}
