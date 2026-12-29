package integration_test

import (
	"bytes"
	"crypto/rand"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
)

const profileOperationPath = "/internal/core/v1/profile-operations/"

func (a studentAPI) patchProfile(t *testing.T, operation string, grant studentapi.Execution, changes any, status int) []byte {
	t.Helper()
	req := a.request(t, contextPath+a.id+"/profile", map[string]any{
		"operation_id": operation, "execution": grant, "changes": changes,
	})
	req.Method = http.MethodPatch
	w := httptest.NewRecorder()
	a.routes.ServeHTTP(w, req)
	if w.Code != status {
		t.Fatalf("profile PATCH got %d %s, want %d", w.Code, w.Body, status)
	}
	return w.Body.Bytes()
}

func checkProfileJSON(t *testing.T, response []byte, expected any) {
	t.Helper()
	var got, want any
	must(t, json.Unmarshal(response, &got))
	raw, err := json.Marshal(expected)
	must(t, err)
	must(t, json.Unmarshal(raw, &want))
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %s, want %s", response, raw)
	}
}

func TestStudentProfileHistory(t *testing.T) {
	a := newStudentAPI(t)
	path := contextPath + a.id + "/profile"
	grant := claim(1, time.Now().Add(time.Hour))
	a.command(t, "register", grant, 200)
	goal := a.save(t, goalWrite(grant, "  Для рабочих созвонов!  ")).Goal
	_, err := a.db.ExecContext(t.Context(), "UPDATE core.students SET current_cefr='B2' WHERE id=$1", a.id)
	must(t, err)
	context := map[string]any{"student_id": a.id, "current_cefr": "B2", "goal": goal}
	check := func(profile map[string]any) {
		t.Helper()
		checkProfileJSON(t, a.call(t, path, nil, 200), map[string]any{"context": context, "profile": profile})
		checkProfileJSON(t, a.call(t, contextPath+a.id+"/context", nil, 200), context)
	}
	check(map[string]any{"self_reported_cefr": nil, "self_reported_skills": []any{}})
	listening := map[string]string{"skill": "listening", "assessment": "strength", "description": "  Речь понимаю уверенно.  "}
	speaking := map[string]string{"skill": "speaking", "assessment": "weakness", "description": "Говорить трудно!"}
	profile := map[string]any{
		"self_reported_cefr": "A2", "self_reported_skills": []any{listening, speaking},
		"experience": "Учил в школе", "preferred_address": "Саша", "desired_result": "Говорить без пауз",
		"deadline": "к маю", "availability": "по вечерам",
	}
	first, second := rand.Text(), rand.Text()
	original := a.patchProfile(t, first, grant, profile, 200)
	checkProfileJSON(t, original, map[string]any{"student_id": a.id, "operation_id": first, "status": "completed", "profile": profile})
	a.db = database(t, nil)
	a.routes, err = app.NewDependencies(a.db).NewAgentRoutes(a.token, 5*time.Second)
	must(t, err)
	check(profile)
	changes := map[string]any{"self_reported_cefr": "B1"}
	saved := a.patchProfile(t, second, grant, changes, 200)
	if !bytes.Equal(saved, a.patchProfile(t, second, grant, changes, 200)) {
		t.Fatal("duplicate did not return the same result")
	}
	if !bytes.Equal(original, a.call(t, profileOperationPath+first, nil, 200)) {
		t.Fatal("operation lookup lost the first snapshot")
	}
	expired := time.Date(2000, 1, 1, 0, 0, 0, 0, time.UTC)
	_, err = a.db.ExecContext(t.Context(), "UPDATE core.students SET lease_expires_at=$2 WHERE id=$1", a.id, expired)
	must(t, err)
	grant.LeaseExpiresAt = expired.Format(time.RFC3339)
	if !bytes.Equal(original, a.patchProfile(t, first, grant, profile, 200)) {
		t.Fatal("committed operation changed after expiry")
	}
	profile["self_reported_skills"] = []any{speaking, listening}
	a.patchProfile(t, first, grant, profile, 409)
	denied := rand.Text()
	a.patchProfile(t, denied, grant, map[string]any{"self_reported_cefr": "C2"}, 403)
	a.call(t, profileOperationPath+denied, nil, 404)
	profile["self_reported_skills"] = []any{listening, speaking}
	profile["self_reported_cefr"] = "B1"
	checkProfileJSON(t, saved, map[string]any{"student_id": a.id, "operation_id": second, "status": "completed", "profile": profile})
	check(profile)
	if !value[bool](t, a.db, `SELECT self_reported_cefr = 'B1' AND current_cefr = 'B2'
		AND jsonb_array_length(self_reported_skills) = 2
		AND (SELECT count(*) FROM core.profile_operations WHERE student_id=$1) = 2
		FROM core.students WHERE id=$1`, a.id) {
		t.Fatal("unexpected persisted profile or operation count")
	}
}

func TestStudentProfileChanges(t *testing.T) {
	a := newStudentAPI(t)
	grant := claim(1, time.Now().Add(time.Hour))
	a.command(t, "register", grant, 200)
	patch := func(changes string) {
		t.Helper()
		a.patchProfile(t, rand.Text(), grant, json.RawMessage(changes), 200)
	}
	path := contextPath + a.id + "/profile"
	check := func(want string) {
		t.Helper()
		var result struct{ Profile json.RawMessage }
		must(t, json.Unmarshal(a.call(t, path, nil, 200), &result))
		checkProfileJSON(t, result.Profile, json.RawMessage(want))
	}
	patch(`{"self_reported_cefr":"from_scratch"}`)
	check(`{"self_reported_cefr":"from_scratch","self_reported_skills":[]}`)
	patch(`{"self_reported_cefr":"C2","self_reported_skills":[
		{"skill":"grammar","assessment":"strength","description":"Правила знаю"},
		{"skill":"grammar","assessment":"weakness","description":"Применять трудно"}]}`)
	id := rand.Text()
	a.patchProfile(t, id, grant, json.RawMessage(`{"experience":"школа","availability":"утром"}`), 200)
	a.patchProfile(t, id, grant, json.RawMessage(`{"availability":"утром","experience":"школа"}`), 200)
	a.patchProfile(t, id, grant, json.RawMessage(`{"availability":"утром","experience":"школа","self_reported_cefr":null}`), 409)
	check(`{"self_reported_cefr":"C2","experience":"школа","availability":"утром","self_reported_skills":[
		{"skill":"grammar","assessment":"strength","description":"Правила знаю"},
		{"skill":"grammar","assessment":"weakness","description":"Применять трудно"}]}`)
	patch(`{"self_reported_skills":[],"self_reported_cefr":null}`)
	check(`{"self_reported_cefr":null,"experience":"школа","availability":"утром","self_reported_skills":[]}`)
}

func TestStudentProfileAuthorization(t *testing.T) {
	a := newStudentAPI(t)
	path := contextPath + a.id + "/profile"
	grant := claim(1, time.Now().Add(time.Hour))
	id := rand.Text()
	changes := map[string]any{"self_reported_cefr": "B1"}
	a.patchProfile(t, id, grant, changes, 403)
	a.command(t, "register", grant, 200)
	a.patchProfile(t, id, claim(1, time.Now().Add(time.Hour)), changes, 403)
	untrusted := a
	untrusted.token = "wrong"
	untrusted.patchProfile(t, id, grant, changes, 401)
	a.patchProfile(t, id, grant, changes, 200)
	other := a
	other.id = string(resolve(t, studentService(a.db), start()))
	other.call(t, path, nil, 403)
	other.call(t, profileOperationPath+id, nil, 403)
	other.command(t, "register", grant, 200)
	other.patchProfile(t, id, grant, changes, 403)
	_, err := a.db.ExecContext(t.Context(), "UPDATE core.students SET deletion_requested_at=now() WHERE id=$1", a.id)
	must(t, err)
	a.call(t, path, nil, 404)
	a.call(t, profileOperationPath+id, nil, 404)
	a.patchProfile(t, id, grant, changes, 404)
}

func TestStudentProfileValidation(t *testing.T) {
	a := newStudentAPI(t)
	grant := claim(1, time.Now().Add(time.Hour))
	a.command(t, "register", grant, 200)
	for _, raw := range []string{
		`{}`, `null`, `{"current_cefr":"A2"}`, `{"goal":null}`, `{"knowledge_status":1}`,
		`{"EXPERIENCE":"unknown field"}`, `{"experience":null}`, `{"deadline":""}`, `{"self_reported_cefr":"<nil>"}`, `{"self_reported_cefr":"D1"}`,
		`{"self_reported_skills":null}`,
		`{"self_reported_skills":[{"skill":"grammar","assessment":"strength","description":"OK","score":1}]}`,
		`{"self_reported_skills":[{"skill":"writing","assessment":"strength","description":"OK"}]}`,
		`{"self_reported_skills":[{"skill":"grammar","assessment":"strength","description":"OK"},{"skill":"grammar","assessment":"strength","description":"OK"}]}`,
	} {
		var failure studentapi.Error
		must(t, json.Unmarshal(a.patchProfile(t, rand.Text(), grant, json.RawMessage(raw), 422), &failure))
		if failure.Error.Code != "VALIDATION_ERROR" {
			t.Fatalf("unexpected error for %s", raw)
		}
	}
	if value[int](t, a.db, "SELECT count(*) FROM core.profile_operations WHERE student_id=$1", a.id) != 0 {
		t.Fatal("invalid changes recorded")
	}
}

func TestStudentProfileRollback(t *testing.T) {
	a := newStudentAPI(t)
	grant := claim(1, time.Now().Add(time.Hour))
	a.command(t, "register", grant, 200)
	const rejected = "test-profile-rollback"
	_, err := a.db.ExecContext(t.Context(), `ALTER TABLE core.profile_operations
		ADD CONSTRAINT reject_snapshot CHECK (operation_id <> 'test-profile-rollback') NOT VALID`)
	must(t, err)
	t.Cleanup(func() {
		_, err := a.db.Exec("ALTER TABLE core.profile_operations DROP CONSTRAINT reject_snapshot")
		if err != nil {
			t.Error(err)
		}
	})
	path := contextPath + a.id + "/profile"
	before := a.call(t, path, nil, 200)
	a.patchProfile(t, rejected, grant, map[string]any{"self_reported_cefr": "A1"}, 503)
	a.call(t, profileOperationPath+rejected, nil, 404)
	if !bytes.Equal(before, a.call(t, path, nil, 200)) {
		t.Fatal("profile changed without a committed operation")
	}
}
