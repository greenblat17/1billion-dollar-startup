package integration_test

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"slices"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/riverqueue/river"
	"github.com/riverqueue/river/rivertype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/worker"
)

type dialogue struct {
	t           *testing.T
	db          *sql.DB
	uid         int64
	turns       []dto.Turn
	firstSend   chan struct{}
	release     chan struct{}
	mu          sync.Mutex
	posts       []string
	reads       []string
	sent        []string
	typingAfter []int
	receipts    map[string][]string
}

func (d *dialogue) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Header.Get("Authorization") != "Bearer fixture" || r.Header.Get("X-Student-ID") != d.turns[0].StudentID || r.TLS == nil {
		d.t.Error("untrusted request")
		w.WriteHeader(403)
		return
	}
	id := r.Header.Get("X-Correlation-ID")
	if r.URL.Path == "/internal/agent/v1/delivery-acks" {
		d.ack(w, r, id)
		return
	}
	first := d.turns[0]
	switch {
	case r.Method == "POST" && r.URL.Path == "/internal/agent/v1/text-turns":
		var turn dto.Turn
		if err := json.NewDecoder(r.Body).Decode(&turn); err != nil || turn.RequestID != id || !slices.ContainsFunc(d.turns, func(want dto.Turn) bool { return reflect.DeepEqual(want, turn) }) {
			d.t.Error("payload differs from frozen turn")
			w.WriteHeader(400)
			return
		}
		d.mu.Lock()
		d.posts = append(d.posts, id)
		d.mu.Unlock()
		if id == first.RequestID {
			<-r.Context().Done()
			return
		}
	case r.Method == "GET" && r.URL.Path == "/internal/agent/v1/text-turns/"+first.RequestID && id == first.RequestID:
		d.mu.Lock()
		d.reads = append(d.reads, id)
		d.mu.Unlock()
	default:
		d.t.Error("unexpected Agent request")
		w.WriteHeader(400)
		return
	}
	messages := `[{"message_id":"m1","text":"one"},{"message_id":"m2","text":"two"}]`
	binding := `"trial_lesson_id":"trial-39","workflow_instance_id":"w1","final_message_id":"m2"`
	if id == d.turns[1].RequestID {
		messages = `[{"message_id":"m3","text":"refused"},{"message_id":"m4","text":"lost"}]`
		binding = `"workflow_instance_id":null,"final_message_id":null`
	}
	if id == d.turns[2].RequestID {
		messages = `[{"message_id":"m5","text":"next"}]`
		binding = `"workflow_instance_id":null,"final_message_id":null`
	}
	_, _ = fmt.Fprintf(w, `{"request_id":%q,"student_id":%q,"turn_id":"turn-%s","status":"completed","messages":%s,%s}`, id, first.StudentID, id, messages, binding)
}

func (d *dialogue) ack(w http.ResponseWriter, r *http.Request, id string) {
	body, err := io.ReadAll(r.Body)
	var a dto.DeliveryAck
	if err != nil || r.Method != "POST" || json.Unmarshal(body, &a) != nil || a.RequestID != id || a.StudentID != d.turns[0].StudentID || a.DeliveryID == "" || string(a.TurnID) != "turn-"+id {
		d.t.Error("invalid delivery ack")
		w.WriteHeader(400)
		return
	}
	var valid bool
	err = d.db.QueryRowContext(r.Context(), `SELECT EXISTS(SELECT 1 FROM core.telegram_deliveries d JOIN core.telegram_turns t ON d.turn_id=t.id WHERE d.delivery_id=$1 AND d.message_id=$2 AND d.outcome=$3 AND t.request_id=$4 AND d.external_id=coalesce($5::text,''))`, a.DeliveryID, a.MessageID, a.Outcome, id, a.ExternalID).Scan(&valid)
	if err != nil || !valid {
		d.t.Errorf("receipt differs from committed outcome: %v", err)
	}
	if a.MessageID == "m2" {
		if a.FinalID == nil || *a.FinalID != "m2" || a.WorkflowID == nil || *a.WorkflowID != "w1" {
			d.t.Error("lost workflow binding")
		}
	} else if a.FinalID != nil || a.WorkflowID != nil {
		d.t.Error("wrong workflow binding")
	}
	var fields map[string]any
	if json.Unmarshal(body, &fields) != nil || len(fields) != 9 {
		d.t.Error("missing fields in receipt")
	}
	key := string(a.MessageID)
	d.mu.Lock()
	d.receipts[key] = append(d.receipts[key], string(body))
	attempt := len(d.receipts[key])
	d.mu.Unlock()
	switch {
	case key == "m3":
		http.NotFound(w, r)
		return
	case key == "m4" && attempt == 1:
		w.WriteHeader(503)
		return
	case key == "m5":
		w.WriteHeader(503)
		return
	}
	_, _ = fmt.Fprintf(w, `{"delivery_id":%q,"message_id":%q,"status":"completed"}`, a.DeliveryID, a.MessageID)
}

func (d *dialogue) RoundTrip(r *http.Request) (*http.Response, error) {
	if r.URL.String() == fmt.Sprintf("https://api.telegram.org/bot%d:fixture/sendChatAction", d.uid) {
		var action struct {
			Chat   int64  `json:"chat_id"`
			Action string `json:"action"`
		}
		if r.Method != "POST" || json.NewDecoder(r.Body).Decode(&action) != nil || action.Chat != d.uid || action.Action != "typing" {
			d.t.Error("invalid typing action")
		}
		d.mu.Lock()
		d.typingAfter = append(d.typingAfter, len(d.sent))
		d.mu.Unlock()
		var reserved bool
		if err := d.db.QueryRowContext(r.Context(), `SELECT EXISTS(SELECT 1 FROM core.telegram_deliveries WHERE reserved_until IS NOT NULL AND outcome IS NULL)`).Scan(&reserved); err != nil || reserved {
			d.t.Error("premature send reservation", err)
		}
		return nil, errors.New("typing unavailable")
	}
	var send struct {
		Markup *dto.Keyboard `json:"reply_markup"`
		Chat   int64         `json:"chat_id"`
		Text   string        `json:"text"`
	}
	if r.URL.String() != fmt.Sprintf("https://api.telegram.org/bot%d:fixture/sendMessage", d.uid) || r.Method != "POST" || json.NewDecoder(r.Body).Decode(&send) != nil || send.Chat != d.uid {
		d.t.Error("invalid send")
		return nil, errors.New("invalid request")
	}
	if send.Text == "two" {
		want := &dto.Keyboard{Rows: [][]dto.Button{{{Text: "Подключиться к уроку", WebApp: dto.WebApp{URL: "https://lesson.example.test/?lesson_id=trial-39"}}}}}
		if !reflect.DeepEqual(send.Markup, want) {
			d.t.Error("missing or wrong lesson link")
		}
	} else if send.Markup != nil {
		d.t.Error("unexpected keyboard")
	}
	var reserved int
	err := d.db.QueryRowContext(r.Context(), `SELECT count(*) FROM core.telegram_deliveries WHERE body=$1 AND reserved_until IS NOT NULL AND outcome IS NULL`, send.Text).Scan(&reserved)
	if err != nil || reserved != 1 {
		d.t.Error("send without committed reservation", err)
	}
	d.mu.Lock()
	d.sent = append(d.sent, send.Text)
	index := len(d.sent)
	d.mu.Unlock()
	if index == 1 {
		close(d.firstSend)
		select {
		case <-d.release:
		case <-r.Context().Done():
			return nil, r.Context().Err()
		}
	}
	status := 200
	body := fmt.Sprintf(`{"ok":true,"result":{"message_id":%d,"chat":{"id":%d}}}`, 100+index, d.uid)
	switch send.Text {
	case "refused":
		status, body = 403, `{"ok":false,"error_code":403}`
	case "lost":
		<-r.Context().Done()
		return nil, r.Context().Err()
	}
	return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(body))}, nil
}

func (d *dialogue) run(server *httptest.Server, stage int) func() {
	t := d.t
	cfg := map[string]string{
		"TELEGRAM_MINI_APP_URL": "https://lesson.example.test/",
		"CORE_AGENT_TIMEOUT":    "750ms",
		"TELEGRAM_SEND_TIMEOUT": "4s",
		"CORE_AGENT_MAX_CALLS":  "3",
		"AGENT_BASE_URL":        server.URL,
		"CORE_TO_AGENT_TOKEN":   "fixture",
		"TELEGRAM_BOT_TOKEN":    fmt.Sprintf("%d:fixture", d.uid),
	}
	gate := river.WorkerMiddlewareFunc(func(ctx context.Context, j *rivertype.JobRow, next func(context.Context) error) error {
		var args worker.DispatchArgs
		if err := json.Unmarshal(j.EncodedArgs, &args); err != nil {
			return err
		}
		var request string
		if err := d.db.QueryRowContext(ctx, "SELECT request_id FROM core.telegram_turns WHERE id=$1", args.TurnID).Scan(&request); err != nil {
			return err
		}
		position := slices.IndexFunc(d.turns, func(r dto.Turn) bool { return r.RequestID == request })
		if position < 0 || position > stage {
			return river.JobSnooze(time.Second)
		}
		if args.DeliveryID != "" && stage == 0 {
			return errors.New("stop before reservation")
		}
		if args.DeliveryID != "" && stage == 1 {
			var attempts int
			if err := d.db.QueryRowContext(ctx, "SELECT receipt_attempts FROM core.telegram_deliveries WHERE delivery_id=$1", args.DeliveryID).Scan(&attempts); err != nil {
				return err
			}
			if attempts > 0 {
				return river.JobSnooze(time.Second)
			}
		}
		return next(ctx)
	})
	w, err := app.NewDependencies(d.db).NewTextWorker(func(name string) string { return cfg[name] }, server.Client().Transport, d, gate)
	must(t, err)
	ctx, cancel := context.WithCancel(t.Context())
	done := make(chan error, 1)
	go func() { done <- w.Run(ctx) }()
	stop := sync.OnceFunc(func() {
		cancel()
		select {
		case err := <-done:
			must(t, err)
		case <-time.After(12 * time.Second):
			t.Fatal("worker shutdown timeout")
		}
	})
	t.Cleanup(stop)
	return stop
}

func TestTelegramDelivery(t *testing.T) {
	db := database(t, nil)
	db.SetMaxOpenConns(16)
	uid := registered(t, db)
	s := telegramService(t, db, past)
	for i, body := range []string{"original", "/start", "next input"} {
		id := int64(i + 1)
		must(t, s.Accept(t.Context(), message(uid, id, body)))
		must(t, freeze(t.Context(), telegramService(t, db, time.Now), db, uid, id))
	}
	turns := frozen(t, s, db, uid)
	if len(turns) != 3 || turns[0].Input.Messages[0].Text != "original" {
		t.Fatal("unexpected frozen input")
	}
	_, err := db.ExecContext(t.Context(), `INSERT INTO core.lessons(id,student_id,lesson_type,status,starts_at,timezone,duration_minutes) VALUES ('trial-39',$1,'trial','scheduled',now(),'UTC',20)`, turns[0].StudentID)
	must(t, err)
	d := &dialogue{t: t, db: db, uid: uid, turns: turns, firstSend: make(chan struct{}), release: make(chan struct{}), receipts: map[string][]string{}}
	server := httptest.NewTLSServer(d)
	t.Cleanup(server.Close)

	stop := d.run(server, 0)
	waitUntil(t, func() bool {
		return value[int](t, db, `SELECT count(*) FROM core.telegram_deliveries d JOIN core.river_job j ON d.job_id=j.id WHERE d.message_id IN ('m1','m2') AND d.reserved_until IS NULL AND j.state='discarded'`) == 2
	})
	stop()
	if value[string](t, db, `SELECT string_agg(message_id||':'||body,',' ORDER BY position_index) FROM core.telegram_deliveries WHERE message_id IN ('m1','m2')`) != "m1:one,m2:two" || len(d.sent) != 0 {
		t.Fatal("reply not durable before first send")
	}
	if !slices.Equal(d.posts, []string{turns[0].RequestID}) || !slices.Equal(d.reads, d.posts) {
		t.Fatal("expected one POST and recovery GET", d.posts, d.reads)
	}
	t.Logf("AC-2: POST timeout, GET original request %s; m1 and m2 committed before restart, no send", turns[0].RequestID)

	stop = d.run(server, 1)
	select {
	case <-d.firstSend:
	case <-time.After(10 * time.Second):
		t.Fatal("no send")
	}
	waitUntil(t, func() bool {
		return value[bool](t, db, `SELECT EXISTS(SELECT 1 FROM core.telegram_deliveries WHERE message_id='m3')`)
	})
	if value[int](t, db, `SELECT count(*) FROM core.telegram_deliveries WHERE message_id IN ('m1','m2','m3','m4') AND outcome IS NOT NULL`) != 0 {
		t.Fatal("overlapping or reordered sends")
	}
	close(d.release)
	waitUntil(t, func() bool {
		return value[bool](t, db, `SELECT EXISTS(SELECT 1 FROM core.telegram_deliveries WHERE message_id='m4' AND reserved_until IS NOT NULL)`)
	})
	waitUntil(t, func() bool {
		return value[int](t, db, `SELECT count(*) FROM core.telegram_deliveries d
 JOIN core.river_job j ON j.id=d.job_id
 WHERE d.message_id='m4' AND d.outcome='unknown' AND d.receipt_attempts=1
 AND j.state IN ('available','scheduled')`) == 1
	})
	stop()
	if len(d.receipts["m4"]) != 1 || !slices.Equal(d.sent, []string{"one", "two", "refused", "lost"}) {
		t.Fatal(d.sent)
	}
	t.Log("AC-1: second reply saved before first acceptance; sends one, two, refused, lost in order")
	stop = d.run(server, 2)
	waitUntil(t, func() bool {
		return value[int](t, db, `SELECT count(*) FROM core.telegram_deliveries WHERE message_id IN ('m1','m2','m3','m4','m5') AND receipt_status IS NOT NULL`) == 5
	})
	stop()
	if !slices.Equal(d.sent, []string{"one", "two", "refused", "lost", "next"}) || !slices.Equal(d.posts, []string{turns[0].RequestID, turns[1].RequestID, turns[2].RequestID}) || len(d.reads) != 1 {
		t.Fatal("unexpected replay", d.sent, d.posts, d.reads)
	}
	if !slices.Equal(d.typingAfter, []int{1, 3}) {
		t.Fatal("typing must precede only the second part of each reply", d.typingAfter)
	}
	for i, want := range []struct {
		status   string
		attempts int
	}{
		{"accepted:101:confirmed", 1},
		{"accepted:102:confirmed", 1},
		{"failed::failed", 1},
		{"unknown::confirmed", 2},
		{"accepted:105:failed", 3},
	} {
		key := "m" + strconv.Itoa(i+1)
		got := value[string](t, db, `SELECT outcome||':'||external_id||':'||receipt_status||':'||receipt_attempts FROM core.telegram_deliveries WHERE message_id=$1`, key)
		if got != fmt.Sprintf("%s:%d", want.status, want.attempts) || len(d.receipts[key]) != want.attempts {
			t.Fatal(key, got, d.receipts[key])
		}
		if !strings.HasPrefix(got, "accepted") && strings.Contains(d.receipts[key][0], `"external_message_id":"`) {
			t.Fatal("unexpected Telegram acceptance")
		}
	}
	if d.receipts["m4"][0] != d.receipts["m4"][1] {
		t.Fatal("changed receipt")
	}
	t.Log("AC-3: accepted 101/102, refused failed, timeout unknown; identical receipt after restart; 404 once and 503 capped at 3; no repeated send or generation")
}
