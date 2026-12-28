package integration_test

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"slices"
	"sync/atomic"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/dto"
)

func frozenDialogue(t *testing.T, count int) *dialogue {
	db := database(t, nil)
	db.SetMaxOpenConns(16)
	uid := registered(t, db)
	intake := telegramService(t, db, past)
	svc := telegramService(t, db, time.Now)
	for i := range count {
		id := int64(i + 1)
		must(t, intake.Accept(t.Context(), message(uid, id, fmt.Sprintf("input-%d", id))))
		must(t, freeze(t.Context(), svc, db, uid, id))
	}
	turns := frozen(t, svc, db, uid)
	if len(turns) != count {
		t.Fatal("missing turns")
	}
	d := &dialogue{t: t, db: db, uid: uid, turns: turns, firstSend: make(chan struct{}), release: make(chan struct{}), receipts: map[string][]string{}}
	close(d.release)
	return d
}

func (d *dialogue) agentServer(turn func(http.ResponseWriter, *http.Request, string)) *httptest.Server {
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		id := r.Header.Get("X-Correlation-ID")
		if r.URL.Path == "/internal/agent/v1/delivery-acks" {
			d.ack(w, r, id)
			return
		}
		switch r.Method {
		case "GET":
			if r.URL.Path != "/internal/agent/v1/text-turns/"+id {
				d.t.Error("lookup changed request ID")
			}
		case "POST":
			var req dto.Turn
			if json.NewDecoder(r.Body).Decode(&req) != nil || req.RequestID != id || req.StudentID != d.turns[0].StudentID {
				d.t.Error("wrong submission")
			}
		default:
			d.t.Error("unexpected method")
		}
		turn(w, r, id)
	}))
	d.t.Cleanup(server.Close)
	return server
}

func (d *dialogue) completed(w http.ResponseWriter, id, text string) {
	_, _ = fmt.Fprintf(w, `{"request_id":%q,"student_id":%q,"turn_id":"turn-%s","status":"completed","messages":[{"message_id":"msg-%s","text":%q}],"workflow_instance_id":null,"final_message_id":null}`, id, d.turns[0].StudentID, id, id, text)
}

func (d *dialogue) confirmed(id string) bool {
	return value[bool](d.t, d.db, "SELECT EXISTS (SELECT 1 FROM core.telegram_deliveries WHERE message_id=$1 AND receipt_status='confirmed')", "msg-"+id)
}

func TestTelegramWaitForRunning(t *testing.T) {
	d := frozenDialogue(t, 2)
	first, second := d.turns[0].RequestID, d.turns[1].RequestID
	var posts, reads, next atomic.Int32
	var restarted atomic.Bool
	server := d.agentServer(func(w http.ResponseWriter, r *http.Request, id string) {
		switch id {
		case first:
			if r.Method == "POST" {
				posts.Add(1)
				<-r.Context().Done()
				return
			}
			if reads.Add(1) <= 2 {
				w.WriteHeader(http.StatusAccepted)
				_, _ = fmt.Fprintf(w, `{"request_id":%q,"student_id":%q,"status":"running"}`, id, d.turns[0].StudentID)
				return
			}
			if !restarted.Load() {
				t.Error("early lookup")
			}
			d.completed(w, id, "late answer")
		case second:
			next.Add(1)
			if !restarted.Load() || reads.Load() != 3 {
				t.Error("next request overtook the running turn")
			}
			d.completed(w, id, "following answer")
		default:
			t.Error("unknown turn")
		}
	})
	stop := d.run(server, 2)
	waitUntil(t, func() bool {
		return reads.Load() == 2 && value[bool](t, d.db, `SELECT j.state<>'running' FROM core.telegram_responses r JOIN core.telegram_turns t ON t.id=r.turn_id JOIN core.river_job j ON r.job_id=j.id WHERE t.request_id=$1`, first)
	})
	stop()
	failure := value[string](t, d.db, `SELECT coalesce(r.failure,'') FROM core.telegram_responses r JOIN core.telegram_turns t ON t.id=r.turn_id WHERE t.request_id=$1`, first)
	if failure != "" {
		t.Errorf("POST timeout, two GET 202: %s", failure)
	}
	restarted.Store(true)
	stop = d.run(server, 2)
	waitUntil(t, func() bool { return d.confirmed(second) })
	stop()
	if posts.Load() != 1 || reads.Load() != 3 || next.Load() != 1 || !d.confirmed(first) || !slices.Equal(d.sent, []string{"late answer", "following answer"}) {
		t.Fatalf("first POST=%d GET=%d next=%d sends=%q", posts.Load(), reads.Load(), next.Load(), d.sent)
	}
	t.Logf("MAJOR-1: %s POST timeout, GET 202 twice, restart, GET 200, one delivery then next turn", first)
}

func TestTelegramFailureNotification(t *testing.T) {
	d := frozenDialogue(t, 3)
	first, second, third := d.turns[0].RequestID, d.turns[1].RequestID, d.turns[2].RequestID
	var failed, ok, unavailable atomic.Int32
	server := d.agentServer(func(w http.ResponseWriter, r *http.Request, id string) {
		switch id {
		case first:
			failed.Add(1)
			w.WriteHeader(500)
			_, _ = fmt.Fprintf(w, `{"request_id":%q,"correlation_id":%q,"error":{"code":"INTERNAL_ERROR","message":"internal error","retryable":false}}`, id, id)
		case second:
			ok.Add(1)
			d.completed(w, id, "continued")
		case third:
			unavailable.Add(1)
			w.WriteHeader(503)
		default:
			t.Error("unknown turn")
		}
	})
	stop := d.run(server, 1)
	waitUntil(t, func() bool { return d.confirmed(second) })
	stop()
	const notice = "Не удалось получить ответ. Попробуйте ещё раз позже."
	if !slices.Equal(d.sent, []string{notice, "continued"}) {
		t.Errorf("terminal 500 then success: sends=%q", d.sent)
	}
	stop = d.run(server, 2)
	waitUntil(t, func() bool {
		return value[bool](t, d.db, `SELECT r.failure IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM core.telegram_deliveries d WHERE d.turn_id=t.id AND d.outcome IS NULL)
   FROM core.telegram_responses r JOIN core.telegram_turns t ON t.id=r.turn_id WHERE t.request_id=$1`, third)
	})
	stop()
	if failed.Load() != 1 || ok.Load() != 1 || unavailable.Load() != 3 || !slices.Equal(d.sent, []string{notice, "continued", notice}) || len(d.receipts) != 1 || len(d.receipts["msg-"+second]) != 1 {
		t.Fatalf("500 calls=%d success calls=%d 503 calls=%d sends=%q receipts=%d", failed.Load(), ok.Load(), unavailable.Load(), d.sent, len(d.receipts))
	}
	if value[int](t, d.db, `SELECT count(*) FROM core.telegram_responses r JOIN core.telegram_turns t ON t.id=r.turn_id
 JOIN core.telegram_deliveries d ON d.turn_id=t.id
 WHERE t.request_id IN ($1,$2) AND r.failure IS NOT NULL AND r.agent_turn_id IS NULL AND d.message_id IS NULL
 AND d.outcome='accepted' AND d.receipt_attempts=0`, first, third) != 2 {
		t.Fatal("invalid notification or fabricated Agent message")
	}
	t.Log("MAJOR-2: terminal 500, one notice, next answer, restart, persistent 503 capped at 3; no duplicate or fabricated receipt")
}

func TestTelegramNotificationRespectsDeletion(t *testing.T) {
	d := frozenDialogue(t, 1)
	server := d.agentServer(func(w http.ResponseWriter, r *http.Request, id string) { w.WriteHeader(403) })
	stop := d.run(server, 0)
	waitUntil(t, func() bool {
		return value[bool](t, d.db, `SELECT EXISTS(SELECT 1 FROM core.telegram_turns t JOIN core.telegram_deliveries d ON t.id=d.turn_id
 JOIN core.river_job j ON j.id=d.job_id WHERE t.request_id=$1 AND j.state='discarded')`, d.turns[0].RequestID)
	})
	stop()
	_, err := d.db.ExecContext(t.Context(), "UPDATE core.students SET deletion_requested_at=now() WHERE telegram_user_id=$1", d.uid)
	must(t, err)
	stop = d.run(server, 2)
	waitUntil(t, func() bool {
		return value[bool](t, d.db, `SELECT receipt_status IS NOT DISTINCT FROM 'cancelled' FROM core.telegram_deliveries d JOIN core.telegram_turns t ON t.id=d.turn_id WHERE t.request_id=$1`, d.turns[0].RequestID)
	})
	stop()
	if len(d.sent) != 0 || len(d.receipts) != 0 {
		t.Fatal("contacted student pending deletion")
	}
	t.Log("MAJOR-2: queued notice cancelled after deletion request before restart, zero sends")
}
