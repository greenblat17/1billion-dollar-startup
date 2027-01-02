package livekit

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"strings"
	"time"

	"github.com/livekit/protocol/auth"
	"github.com/livekit/protocol/livekit"
	lksdk "github.com/livekit/server-sdk-go/v2"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
)

type Client struct {
	api               *lksdk.LiveKitAPI
	key, secret, name string
}

func New(base, key, secret, name string) (*Client, error) {
	u, err := url.Parse(base)
	if err != nil || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		key == "" || secret == "" || strings.TrimSpace(name) == "" {
		return nil, errors.New("invalid LiveKit voice configuration")
	}
	local := u.Hostname() == "127.0.0.1" && (u.Scheme == "http" || u.Scheme == "ws")
	if u.Scheme != "https" && u.Scheme != "wss" && !local {
		return nil, errors.New("insecure LiveKit URL")
	}
	api, err := lksdk.NewLiveKitAPI(lksdk.WithURL(base), lksdk.WithAPIKey(key, secret))
	if err != nil {
		return nil, err
	}
	return &Client{api: api, key: key, secret: secret, name: name}, nil
}

func (c *Client) Dispatch(ctx context.Context, r entity.Reservation, known string) (string, error) {
	rooms, err := c.api.Room().ListRooms(ctx, &livekit.ListRoomsRequest{Names: []string{r.Room}})
	if err != nil {
		return "", err
	}
	if len(rooms.Rooms) == 0 {
		if known != "" {
			return "", entity.Stale
		}
		if _, err := c.api.Room().CreateRoom(ctx, &livekit.CreateRoomRequest{Name: r.Room, DepartureTimeout: 90}); err != nil {
			return "", err
		}
	}
	list, err := c.api.AgentDispatch().ListDispatch(ctx, &livekit.ListAgentDispatchRequest{Room: r.Room})
	if err != nil {
		return "", err
	}
	expected := dto.Metadata{Session: r.Session, Epoch: r.Epoch, Room: r.Room, Participant: r.Participant}
	var id string
	for _, d := range list.AgentDispatches {
		if d.AgentName == "" {
			continue
		}
		if d.AgentName != c.name || d.Room != r.Room || d.Id == "" || id != "" {
			return "", entity.Stale
		}
		var actual dto.Metadata
		if err := json.Unmarshal([]byte(d.Metadata), &actual); err != nil {
			return "", entity.Stale
		}
		if known != "" && known == d.Id && actual.Epoch > 0 && actual.Epoch <= r.Epoch {
			expected.Epoch = actual.Epoch
		}
		if actual != expected {
			return "", entity.Stale
		}
		id = d.Id
	}
	if known != "" && known != id {
		return "", entity.Stale
	}
	if id != "" {
		return id, nil
	}
	body, err := json.Marshal(expected)
	if err != nil {
		return "", err
	}
	d, err := c.api.AgentDispatch().CreateDispatch(lksdk.WithFailover(ctx, false), &livekit.CreateAgentDispatchRequest{
		Room: r.Room, AgentName: c.name, Metadata: string(body),
	})
	if err != nil {
		return "", err
	}
	if d.Id == "" || d.Room != r.Room || d.AgentName != c.name || d.Metadata != string(body) {
		return "", entity.Stale
	}
	return d.Id, nil
}

func (c *Client) Token(r entity.Reservation) (string, error) {
	g := &auth.VideoGrant{RoomJoin: true, Room: r.Room}
	g.SetCanPublish(true)
	g.SetCanSubscribe(true)
	g.SetCanPublishSources([]livekit.TrackSource{livekit.TrackSource_MICROPHONE})
	g.SetCanPublishData(false)
	return auth.NewAccessToken(c.key, c.secret).SetIdentity(r.Participant).SetVideoGrant(g).SetValidFor(5 * time.Minute).ToJWT()
}

func (c *Client) Close(ctx context.Context, room string) error {
	list, err := c.api.Room().ListRooms(ctx, &livekit.ListRoomsRequest{Names: []string{room}})
	if err != nil || len(list.Rooms) == 0 {
		return err
	}
	_, err = c.api.Room().DeleteRoom(ctx, &livekit.DeleteRoomRequest{Room: room})
	return err
}
