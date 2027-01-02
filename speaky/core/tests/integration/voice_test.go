package integration_test

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers/voiceapi"
)

type voiceFixture struct {
	db                                                      *sql.DB
	core                                                    *httptest.Server
	student, lesson, bot, login, foreign, session, identity string
	userID                                                  int64
	prepares                                                atomic.Int64
	epoch                                                   atomic.Int64
}

func signLogin(token string, user int64, at time.Time) string {
	raw := fmt.Sprintf(`{"id":%d,"first_name":"Voice Test"}`, user)
	date := strconv.FormatInt(at.Unix(), 10)
	key := hmac.New(sha256.New, []byte("WebAppData"))
	key.Write([]byte(token))
	mac := hmac.New(sha256.New, key.Sum(nil))
	_, _ = fmt.Fprintf(mac, "auth_date=%s\nquery_id=test\nuser=%s", date, raw)
	return url.Values{"query_id": {"test"}, "user": {raw}, "auth_date": {date}, "hash": {hex.EncodeToString(mac.Sum(nil))}}.Encode()
}

func newVoice(t *testing.T, base, public, secret string) *voiceFixture {
	t.Helper()
	f := &voiceFixture{db: database(t, nil), bot: rand.Text(), session: rand.Text(), identity: rand.Text()}
	f.db.SetMaxOpenConns(5)
	d := app.NewDependencies(f.db)
	owner, other := start(), start()
	f.student = string(resolve(t, d.Students, owner))
	resolve(t, d.Students, other)
	f.userID = owner.SenderID
	f.login = signLogin(f.bot, f.userID, time.Now())
	f.foreign = signLogin(f.bot, other.SenderID, time.Now())
	err := f.db.QueryRowContext(t.Context(), `INSERT INTO core.lessons(student_id,lesson_type,status,starts_at,timezone,duration_minutes)
 VALUES($1,'trial','scheduled',now(),'UTC',20) RETURNING id`, f.student).Scan(&f.lesson)
	if err != nil {
		t.Fatal(err)
	}
	bearer := rand.Text()
	agent := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+bearer || r.Header.Get("X-Student-ID") != f.student || r.Header.Get("X-Correlation-ID") == "" {
			t.Error("untrusted Agent request")
			w.WriteHeader(403)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		const path = "/internal/agent/v1/voice-sessions"
		if r.Method == "GET" && r.URL.Path == path+"/"+f.session {
			_ = json.NewEncoder(w).Encode(map[string]any{"voice_session_id": f.session, "lesson_id": f.lesson, "conversation_id": "c", "connection_epoch": f.epoch.Load(), "agent_ready": false, "status": "connecting", "termination_reason": nil, "timer": map[string]any{"elapsed_ms": 20000, "running": false, "as_of": time.Now().UTC()}})
			return
		}
		var p map[string]any
		if r.Method != "POST" || r.URL.Path != path || json.NewDecoder(r.Body).Decode(&p) != nil || len(p) != 6 || p["student_id"] != f.student || p["lesson_id"] != f.lesson || p["type"] != "trial" || p["request_id"] == "" || p["request_id"] == nil {
			t.Error("invalid prepare")
			w.WriteHeader(422)
			return
		}
		n := f.prepares.Add(1)
		epoch := int64(1)
		intent := "join"
		if n > 1 {
			epoch = 3
			intent = "resume"
		}
		if p["intent"] != intent || p["connection_epoch"] != float64(epoch) {
			t.Error("unexpected prepare generation")
			w.WriteHeader(409)
			return
		}
		f.epoch.Store(epoch)
		_ = json.NewEncoder(w).Encode(map[string]any{"request_id": p["request_id"], "voice_session_id": f.session, "connection_epoch": epoch, "conversation_id": "c", "workflow_instance_id": "w", "room_name": "speaky_" + f.session, "participant_identity": f.identity})
	}))
	t.Cleanup(agent.Close)
	env := map[string]string{"TELEGRAM_BOT_TOKEN": f.bot, "CORE_TO_AGENT_TOKEN": bearer, "AGENT_BASE_URL": agent.URL, "LIVEKIT_URL": base, "LIVEKIT_PUBLIC_URL": public, "LIVEKIT_API_KEY": "local", "LIVEKIT_API_SECRET": secret, "LIVEKIT_AGENT_NAME": "test-voice"}
	routes, err := d.NewVoiceRoutes(func(k string) string { return env[k] }, agent.Client().Transport, 10*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	f.core = httptest.NewTLSServer(routes)
	t.Cleanup(f.core.Close)
	return f
}

func (f *voiceFixture) request(login, key, body string, want int, out any) error {
	path, method := "/v1/lessons/"+f.lesson, "GET"
	if body != "" {
		path += "/join"
		method = "POST"
	}
	r, err := http.NewRequest(method, f.core.URL+path, strings.NewReader(body))
	if err != nil {
		return err
	}
	r.Header.Set("X-Telegram-Init-Data", login)
	r.Header.Set("Content-Type", "application/json")
	if key != "" {
		r.Header.Set("Idempotency-Key", key)
	}
	resp, err := f.core.Client().Do(r)
	if err != nil {
		return err
	}
	defer func() { _ = resp.Body.Close() }()
	data, err := io.ReadAll(resp.Body)
	if err != nil {
		return err
	}
	if resp.StatusCode != want || resp.Header.Get("Cache-Control") != "no-store" {
		return fmt.Errorf("HTTP %d, want %d with no-store", resp.StatusCode, want)
	}
	if want != 200 && strings.Contains(string(data), "participant_token") {
		return fmt.Errorf("leaked token")
	}
	return json.Unmarshal(data, out)
}

const joinBody = `{"intent":"join"}`
const resumeBody = `{"intent":"resume"}`

func (f *voiceFixture) deny(t *testing.T, login, key, body string, status int, code string) {
	t.Helper()
	var failure voiceapi.PublicError
	if err := f.request(login, key, body, status, &failure); err != nil || string(failure.Code) != code || failure.RequestId == "" {
		t.Fatalf("expected %s, got %s, err=%v", code, failure.Code, err)
	}
}

func (f *voiceFixture) update(t *testing.T, fields string) {
	t.Helper()
	if _, err := f.db.ExecContext(t.Context(), "UPDATE core.lessons SET "+fields+" WHERE id=$1", f.lesson); err != nil {
		t.Fatal(err)
	}
}

func (f *voiceFixture) checkAccess(t *testing.T) {
	t.Helper()
	var l voiceapi.Snapshot
	if err := f.request(f.login, "", "", 200, &l); err != nil || l.LessonId != f.lesson || !l.Availability.CanJoin || l.VoiceSession != nil || l.StartedAt != nil || l.Revision != 1 {
		t.Fatalf("snapshot: %v", err)
	}
	f.deny(t, f.foreign, "k", joinBody, 404, "LESSON_NOT_FOUND")
	f.deny(t, f.foreign, "", "", 404, "LESSON_NOT_FOUND")
	f.deny(t, f.login+"&user=2", "k", joinBody, 401, "AUTH_INVALID")
	f.deny(t, strings.Replace(f.login, "test", "forged", 1), "k", joinBody, 401, "AUTH_INVALID")
	f.deny(t, signLogin(f.bot, f.userID, time.Now().Add(-16*time.Minute)), "k", joinBody, 401, "AUTH_EXPIRED")
	f.deny(t, signLogin(f.bot, f.userID, time.Now().Add(time.Minute)), "k", joinBody, 401, "AUTH_INVALID")
	f.deny(t, f.login, "k", `{"intent":"join","student_id":"other"}`, 422, "INVALID_REQUEST")
	f.deny(t, f.login, "k", resumeBody, 409, "RESUME_UNAVAILABLE")
	f.update(t, "starts_at=now()+interval '6 minutes'")
	f.deny(t, f.login, "k", joinBody, 409, "JOIN_TOO_EARLY")
	f.update(t, "starts_at=now()-interval '16 minutes'")
	f.deny(t, f.login, "k", joinBody, 409, "JOIN_WINDOW_EXPIRED")
	f.update(t, "starts_at=now(),status='cancelled'")
	f.deny(t, f.login, "k", joinBody, 409, "LESSON_TERMINATED")
	f.update(t, "status='scheduled'")
	if _, err := f.db.ExecContext(t.Context(), `INSERT INTO core.lessons(student_id,lesson_type,status,starts_at,started_at,timezone,duration_minutes)
 VALUES($1,'regular','in_progress',now(),now(),'UTC',20)`, f.student); err != nil {
		t.Fatal(err)
	}
	f.deny(t, f.login, "k", joinBody, 409, "SESSION_ALREADY_ACTIVE")
	if _, err := f.db.ExecContext(t.Context(), "UPDATE core.lessons SET status='completed' WHERE student_id=$1 AND lesson_type='regular'", f.student); err != nil {
		t.Fatal(err)
	}
	var attempts int
	if err := f.db.QueryRowContext(t.Context(), "SELECT count(*) FROM core.lesson_joins WHERE lesson_id=$1", f.lesson).Scan(&attempts); err != nil || attempts != 0 || f.prepares.Load() != 0 {
		t.Fatalf("denied requests created side effects: %v", err)
	}
}

func TestVoiceAdmission(t *testing.T) {
	newVoice(t, "https://rtc.invalid", "wss://rtc.invalid", rand.Text()).checkAccess(t)
}
