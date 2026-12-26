package tg05

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"github.com/stretchr/testify/require"
)

const observe = `
select jsonb_build_object(
 'sources',(select jsonb_agg(i order by update_id) from inbox i),
 'jobs',(select jsonb_agg(jsonb_build_object(
  'id',id,'update_id',args->>'update_id','state',state,
  'attempt',attempt,'owners',attempted_by,'limit',max_attempts,
  'errors',array(select e->>'error' from unnest(errors) e),
  'terminal',finalized_at is not null,
  'attempted_at',attempted_at,'scheduled_at',scheduled_at,
  'ageOver5s',state='running' and attempted_at < clock_timestamp()-interval '5 seconds'
 ) order by id) from river_job),
 'runs',(select jsonb_agg(r order by job_id,attempt) from runs r),
 'effects',(select jsonb_agg(e order by ordinal) from effects e),
 'counters',(select jsonb_object_agg(student,counter) from students),
 'w1_sessions',(select count(*) from pg_stat_activity where datname=current_database() and application_name='W1'),
 'w2_sessions',(select count(*) from pg_stat_activity where datname=current_database() and application_name='W2'),
 'w1_transactions',(select count(*) from pg_stat_activity where datname=current_database() and application_name='W1' and xact_start is not null)
)`

type jobState struct {
	ID                  int64
	UpdateID            int64 `json:"update_id,string"`
	State               string
	Attempt, Limit      int
	Owners, Errors      []string
	Terminal, AgeOver5s bool
}

type record struct {
	JobID          int64 `json:"job_id"`
	UpdateID       int64 `json:"update_id"`
	Attempt        int
	Owner, Outcome string
}

type snapshot struct {
	Sources       []update
	Jobs          []jobState
	Runs, Effects []record
	Counters      map[string]int
	Sessions      int `json:"w1_sessions"`
	W2Sessions    int `json:"w2_sessions"`
	Transactions  int `json:"w1_transactions"`
}

func (f fixture) wait(t *testing.T, label string, ready func(snapshot) bool) snapshot {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), transition)
	defer cancel()
	var raw []byte
	ticker := time.NewTicker(20 * time.Millisecond)
	defer ticker.Stop()
	for {
		require.NoError(t, f.db.QueryRow(ctx, observe).Scan(&raw), "%s last observation %s", label, raw)
		var s snapshot
		require.NoError(t, json.Unmarshal(raw, &s))
		if ready == nil || ready(s) {
			t.Logf("%s %s", label, raw)
			return s
		}
		select {
		case <-ctx.Done():
			t.Fatalf("timeout %s %s", label, raw)
		case <-ticker.C:
		}
	}
}

func (s snapshot) counts(t *testing.T, a, b int) {
	t.Helper()
	require.Equal(t, map[string]int{"A": a, "B": b}, s.Counters)
	require.Len(t, s.Effects, a+b)
}

func (s snapshot) single(t *testing.T, state string, outcomes ...string) jobState {
	t.Helper()
	require.Equal(t, []update{a1}, s.Sources)
	require.Len(t, s.Jobs, 1)
	j := s.Jobs[0]
	require.Equal(t, a1.ID, j.UpdateID)
	require.Equal(t, state, j.State)
	require.Equal(t, 3, j.Limit)
	require.Equal(t, len(outcomes), j.Attempt)
	require.Len(t, s.Runs, j.Attempt)
	require.Len(t, j.Owners, j.Attempt)
	for i, outcome := range outcomes {
		require.Equal(t, record{j.ID, a1.ID, i + 1, j.Owners[i], outcome}, s.Runs[i])
	}
	for _, e := range s.Effects {
		require.Equal(t, j.ID, e.JobID)
		require.Equal(t, a1.ID, e.UpdateID)
		require.Equal(t, record{e.JobID, e.UpdateID, e.Attempt, e.Owner, "applied"}, s.Runs[e.Attempt-1])
	}
	require.Equal(t, state == "completed" || state == "cancelled" || state == "discarded", j.Terminal)
	return j
}

func terminal(s snapshot) bool { return len(s.Jobs) == 1 && s.Jobs[0].Terminal }
