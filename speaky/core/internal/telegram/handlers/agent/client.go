package agent

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type Client struct {
	base  string
	token string
	http  http.Client
}

func New(base, token string, timeout time.Duration, transport http.RoundTripper) (*Client, error) {
	u, err := url.Parse(base)
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil ||
		u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		token == "" || strings.ContainsAny(token, " \r\n\t") || timeout <= 0 {
		return nil, errors.New("invalid Agent URL, token or timeout")
	}
	return &Client{
		base:  strings.TrimRight(base, "/") + "/internal/agent/v1",
		token: token,
		http: http.Client{
			Timeout:       timeout,
			Transport:     transport,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
	}, nil
}

func (c *Client) Turn(ctx context.Context, req entity.Request) (entity.Reply, error) {
	path, body := "/text-turns", req.Payload
	if req.Lookup {
		path += "/" + url.PathEscape(req.RequestID)
		body = nil
	}
	var response dto.TurnResponse
	status, err := c.call(ctx, path, req.RequestID, req.StudentID, body, &response)
	if err != nil {
		return entity.Reply{}, err
	}
	return response.Reply(req, status == http.StatusAccepted)
}

func (c *Client) Ack(ctx context.Context, r entity.Receipt) error {
	body, err := json.Marshal(dto.Ack(r))
	if err != nil {
		return err
	}
	var response struct {
		DeliveryID entity.DeliveryID     `json:"delivery_id"`
		MessageID  entity.AgentMessageID `json:"message_id"`
		Status     string                `json:"status"`
	}
	status, err := c.call(ctx, "/delivery-acks", r.RequestID, r.StudentID, body, &response)
	if err != nil {
		return err
	}
	if response.DeliveryID != r.DeliveryID || response.MessageID != r.MessageID {
		return entity.ErrInvalidResponse
	}
	if status == http.StatusAccepted && response.Status == "running" {
		return entity.ErrRetry
	}
	if status != http.StatusOK || response.Status != "completed" {
		return entity.ErrInvalidResponse
	}
	return nil
}

func (c *Client) call(ctx context.Context, path, requestID, student string, body []byte, out any) (int, error) {
	method := http.MethodPost
	if body == nil {
		method = http.MethodGet
	}
	req, err := http.NewRequestWithContext(ctx, method, c.base+path, bytes.NewReader(body))
	if err != nil {
		return 0, entity.ErrRejected
	}
	req.Header.Set("Authorization", "Bearer "+c.token)
	req.Header.Set("X-Student-ID", student)
	req.Header.Set("X-Correlation-ID", requestID)
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.http.Do(req)
	if err != nil {
		return 0, entity.ErrRetry
	}
	defer func() { _ = resp.Body.Close() }()
	status := resp.StatusCode
	dec := json.NewDecoder(resp.Body)
	if status == http.StatusOK || status == http.StatusAccepted {
		dec.DisallowUnknownFields()
		if err := dec.Decode(out); err != nil || dec.Decode(new(any)) != io.EOF {
			return status, entity.ErrRetry
		}
		return status, nil
	}
	var failed struct {
		RequestID     string `json:"request_id"`
		CorrelationID string `json:"correlation_id"`
		Error         struct {
			Code      string `json:"code"`
			Retryable *bool  `json:"retryable"`
		} `json:"error"`
	}
	if dec.Decode(&failed) == nil && failed.RequestID == requestID && failed.CorrelationID == requestID && failed.Error.Retryable != nil {
		if status == http.StatusNotFound && failed.Error.Code == "NOT_FOUND" {
			return status, entity.ErrNotFound
		}
		if *failed.Error.Retryable {
			return status, entity.ErrRetry
		}
		return status, entity.ErrRejected
	}
	if status >= 500 || status == http.StatusTooManyRequests {
		return status, entity.ErrRetry
	}
	return status, entity.ErrRejected
}
