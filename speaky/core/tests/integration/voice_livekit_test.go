//go:build livekit

package integration_test

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/http/httputil"
	"net/url"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
	"github.com/livekit/protocol/auth"
	"github.com/livekit/protocol/livekit"
	"github.com/livekit/protocol/logger"
	lksdk "github.com/livekit/server-sdk-go/v2"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers/voiceapi"
)

func TestVoiceLiveKit(t *testing.T) {
	t.Run("direct", func(t *testing.T) { checkVoiceLiveKit(t, false) })
	t.Run("lost_dispatch_reply", func(t *testing.T) { checkVoiceLiveKit(t, true) })
}

func checkVoiceLiveKit(t *testing.T, dropReply bool) {
	base, secret := os.Getenv("TG36_LIVEKIT_URL"), os.Getenv("LIVEKIT_SECRET")
	target, err := url.Parse(base)
	if err != nil || target.Hostname() != "127.0.0.1" || secret == "" {
		t.Fatal("run tests/voice.sh with an isolated LiveKit")
	}
	api, err := lksdk.NewLiveKitAPI(lksdk.WithURL(base), lksdk.WithAPIKey("local", secret))
	if err != nil {
		t.Fatal(err)
	}
	rtc := httptest.NewTLSServer(httputil.NewSingleHostReverseProxy(target))
	defer rtc.Close()
	public := "wss" + strings.TrimPrefix(rtc.URL, "https")
	proxy := httputil.NewSingleHostReverseProxy(target)
	var drops atomic.Int64
	proxy.ModifyResponse = func(resp *http.Response) error {
		if dropReply && strings.HasSuffix(resp.Request.URL.Path, "/CreateDispatch") && resp.StatusCode == 200 && drops.CompareAndSwap(0, 1) {
			return errors.New("lost dispatch response")
		}
		return nil
	}
	proxy.ErrorHandler = func(w http.ResponseWriter, _ *http.Request, _ error) { w.WriteHeader(503) }
	control := httptest.NewServer(proxy)
	defer control.Close()
	f := newVoice(t, control.URL, public, secret)
	f.checkAccess(t)
	roomName := "speaky_" + f.session
	rooms, err := api.Room().ListRooms(t.Context(), &livekit.ListRoomsRequest{Names: []string{roomName}})
	if err != nil || len(rooms.Rooms) != 0 {
		t.Fatalf("expected no rooms, err=%v", err)
	}
	t.Log("AC-2 foreign=404 early/late=409 invalid/expired=401 prepare=0 rooms=0 dispatch=0")
	if dropReply {
		f.deny(t, f.login, "first", joinBody, 503, "SERVICE_UNAVAILABLE")
		if drops.Load() != 1 {
			t.Fatal("expected lost dispatch response")
		}
	} else {
		var first voiceapi.Connection
		if err := f.request(f.login, "first", joinBody, 200, &first); err != nil {
			t.Fatal(err)
		}
		if first.VoiceSessionId != f.session || first.ConnectionEpoch != 1 || first.Lesson.StartedAt != nil {
			t.Fatal("wrong initial Join")
		}
		verifyGrant(t, first.Connection.ParticipantToken, secret, roomName, f.identity)
	}
	dispatch := func() string {
		t.Helper()
		list, err := api.AgentDispatch().ListDispatch(t.Context(), &livekit.ListAgentDispatchRequest{Room: roomName})
		if err != nil {
			t.Fatal(err)
		}
		var id string
		for _, d := range list.AgentDispatches {
			if d.AgentName == "" {
				continue
			}
			var m map[string]any
			if id != "" || d.AgentName != "test-voice" || d.Room != roomName || json.Unmarshal([]byte(d.Metadata), &m) != nil || len(m) != 4 || m["voice_session_id"] != f.session || m["connection_epoch"] != float64(1) || m["room_name"] != roomName || m["participant_identity"] != f.identity {
				t.Fatal("wrong or duplicate explicit dispatch")
			}
			id = d.Id
		}
		if id == "" {
			t.Fatal("no explicit dispatch")
		}
		return id
	}
	first := dispatch()
	var wg sync.WaitGroup
	var results [2]voiceapi.Connection
	for i := range results {
		wg.Go(func() {
			if err := f.request(f.login, "first", joinBody, 200, &results[i]); err != nil {
				t.Error(err)
			}
		})
	}
	wg.Wait()
	for _, r := range results {
		if r.VoiceSessionId != f.session || r.ConnectionEpoch != 1 || r.Connection.RoomName != roomName || r.Connection.ServerUrl != public || r.Lesson.VoiceSession == nil || r.Lesson.VoiceSession.VoiceSessionId != f.session || r.Lesson.Status != "scheduled" || r.Lesson.Revision != 2 || r.Lesson.StartedAt != nil || r.Lesson.Availability.CanJoin {
			t.Fatal("wrong Join refs or false start")
		}
		verifyGrant(t, r.Connection.ParticipantToken, secret, roomName, f.identity)
	}
	conn := results[0].Connection
	participant := lksdk.NewRoom(nil)
	participant.SetLogger(logger.GetDiscardLogger())
	dialer := websocket.DefaultDialer
	secured := *dialer
	secured.TLSClientConfig = rtc.Client().Transport.(*http.Transport).TLSClientConfig.Clone()
	websocket.DefaultDialer = &secured
	defer func() { websocket.DefaultDialer = dialer }()
	defer participant.Disconnect()
	ctx, cancel := context.WithTimeout(t.Context(), 20*time.Second)
	defer cancel()
	if err := participant.JoinWithContextAndToken(ctx, conn.ServerUrl, conn.ParticipantToken); err != nil {
		t.Fatalf("participant connect: %v", err)
	}
	ticker := time.NewTicker(100 * time.Millisecond)
	defer ticker.Stop()
	var p *livekit.ParticipantInfo
	for {
		p, err = api.Room().GetParticipant(ctx, &livekit.RoomParticipantIdentity{Room: roomName, Identity: f.identity})
		if err != nil || p.Identity != f.identity || participant.Name() != roomName {
			t.Fatalf("participant mismatch: %v", err)
		}
		if p.State == livekit.ParticipantInfo_ACTIVE {
			break
		}
		select {
		case <-ctx.Done():
			t.Fatalf("participant not active: %v", p.State)
		case <-ticker.C:
		}
	}
	t.Logf("AC-1 participant=%s room=%s epoch=1 scheduled started_at=null JWT=5m microphone+subscribe", p.State, roomName)
	f.deny(t, f.login, "first", resumeBody, 409, "IDEMPOTENCY_CONFLICT")
	f.deny(t, f.login, "other", joinBody, 409, "SESSION_ALREADY_ACTIVE")
	var matches bool
	err = f.db.QueryRowContext(t.Context(), `SELECT voice_session_id=$2 AND connection_epoch=1 AND room_name=$3 AND dispatch_id=$4 AND started_at IS NULL
  AND (SELECT count(*) FROM core.lesson_joins WHERE lesson_id=$1)=1 FROM core.lessons WHERE id=$1`, f.lesson, f.session, roomName, first).Scan(&matches)
	if err != nil || !matches || f.prepares.Load() != 1 || dispatch() != first {
		t.Fatalf("replayed Join created multiple attempts, err=%v", err)
	}
	t.Logf("AC-3 lost_reply=%t concurrent replays: prepare=1 dispatch=%s attempts=1 started_at=null", dropReply, first)
	f.update(t, "starts_at=now()-interval '16 minutes'")
	f.deny(t, f.login, "first", joinBody, 409, "JOIN_WINDOW_EXPIRED")
	f.update(t, "status='in_progress',started_at=now()-interval '10 minutes',connection_epoch=2,recovery_deadline=now()+interval '60 seconds',revision=revision+1")
	f.epoch.Store(2)
	var before voiceapi.Snapshot
	if err := f.request(f.login, "", "", 200, &before); err != nil || !before.Availability.CanResume || before.Timer == nil {
		t.Fatalf("no Resume: %v", err)
	}
	f.deny(t, f.login, "first", joinBody, 409, "STALE_VOICE_SESSION")
	var resumed voiceapi.Connection
	if err := f.request(f.login, "resume", resumeBody, 200, &resumed); err != nil {
		t.Fatal(err)
	}
	s := resumed.Lesson
	if resumed.ConnectionEpoch != 3 || resumed.VoiceSessionId != f.session || s.Availability.CanResume || s.VoiceSession == nil || !s.StartedAt.Equal(*before.StartedAt) || !s.VoiceSession.RecoveryDeadline.Equal(*before.VoiceSession.RecoveryDeadline) || s.Timer == nil || s.Timer.ElapsedMs != 20000 || dispatch() != first || f.prepares.Load() != 2 {
		t.Fatal("Resume changed the reservation, start or deadline")
	}
	f.update(t, "stop_intent_id='stop',stop_accepted_at=now()")
	f.deny(t, f.login, "resume", resumeBody, 409, "LESSON_ENDING")
	t.Log("Resume from seeded recovery: epoch 2 -> 3, dispatch, start, deadline preserved, Stop Intent blocks replay")
}

func verifyGrant(t *testing.T, token, secret, room, identity string) {
	t.Helper()
	verifier, err := auth.ParseAPIToken(token)
	if err != nil {
		t.Fatal("invalid token")
	}
	claims, grants, err := verifier.Verify(secret)
	if err != nil || verifier.APIKey() != "local" || grants.Identity != identity || claims.ExpiresAt.Sub(claims.IssuedAt.Time) != 5*time.Minute {
		t.Fatal("invalid LiveKit signature, TTL or participant")
	}
	g := grants.Video
	if g == nil || !g.RoomJoin || g.Room != room || g.RoomCreate || g.RoomAdmin || g.RoomRecord || g.RoomList || !g.GetCanSubscribe() || !g.GetCanPublishSource(livekit.TrackSource_MICROPHONE) || len(g.CanPublishSources) != 1 || g.GetCanPublishData() {
		t.Fatal("incorrect participant grants")
	}
}
