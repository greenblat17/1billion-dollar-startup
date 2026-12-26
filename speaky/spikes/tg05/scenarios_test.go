package tg05

import (
	"context"
	"errors"
	"os"
	"syscall"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/stretchr/testify/require"
)

func TestTG05(t *testing.T) {
	if owner := os.Getenv("TG05_WORKER"); owner != "" {
		serve(t, owner)
		return
	}
	c := postgres(t)
	for i, scenario := range []struct {
		name string
		run  func(*testing.T, fixture)
	}{
		{"AC1_commit", commit},
		{"AC1_rollback", rollback},
		{"AC2_duplicates", duplicates},
		{"AC3_crash", recovery("hold")},
		{"AC3_stale", recovery("late")},
		{"AC5_order", order},
		{"AC6_postcommit", recovery("postcommit")},
		{"AC7_once", failure("once", "completed", "temporary", "applied")},
		{"AC7_exhausted", failure("always", "discarded", "temporary", "temporary", "temporary")},
		{"AC7_invalid", failure("invalid", "cancelled", "validation")},
	} {
		t.Run(scenario.name, func(t *testing.T) { scenario.run(t, c.fresh(t, i)) })
	}
}

func (f fixture) accept(t *testing.T, event update) {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), transition)
	defer cancel()
	require.NoError(t, pgx.BeginFunc(ctx, f.db, func(tx pgx.Tx) error { return f.enqueue(ctx, tx, event) }))
}

func commit(t *testing.T, f fixture) {
	ctx, cancel := context.WithTimeout(t.Context(), transition)
	defer cancel()
	observer, err := f.db.Acquire(ctx)
	require.NoError(t, err)
	defer observer.Release()
	check := func(stage string, n int) {
		var sources, jobs int
		require.NoError(t, observer.QueryRow(ctx, `select (select count(*) from inbox),(select count(*) from river_job)`).Scan(&sources, &jobs))
		t.Logf("observer pid=%d %s sources=%d jobs=%d", observer.Conn().PgConn().PID(), stage, sources, jobs)
		require.Equal(t, []int{n, n}, []int{sources, jobs})
	}
	require.NoError(t, pgx.BeginFunc(ctx, f.db, func(tx pgx.Tx) error {
		require.NoError(t, f.enqueue(ctx, tx, a1))
		check("before commit", 0)
		return nil
	}))
	check("after commit", 1)
	f.wait(t, "committed", nil).single(t, "available")
}

func rollback(t *testing.T, f fixture) {
	ctx, cancel := context.WithTimeout(t.Context(), transition)
	defer cancel()
	fault := errors.New("failure after InsertTx")
	err := pgx.BeginFunc(ctx, f.db, func(tx pgx.Tx) error {
		if err := f.enqueue(ctx, tx, a1); err != nil {
			return err
		}
		return fault
	})
	require.ErrorIs(t, err, fault)
	s := f.wait(t, "after rollback", nil)
	require.Empty(t, s.Sources)
	require.Empty(t, s.Jobs)
	s.counts(t, 0, 0)
	f.start(t, "W2", "normal")
	f.accept(t, b1)
	s = f.wait(t, "B1 positive control after rollback", terminal)
	require.Equal(t, []update{b1}, s.Sources)
	require.Equal(t, "completed", s.Jobs[0].State)
	require.Len(t, s.Runs, 1)
	s.counts(t, 0, 1)
	require.Equal(t, b1.ID, s.Effects[0].UpdateID)
}

func duplicates(t *testing.T, f fixture) {
	ctx, cancel := context.WithTimeout(t.Context(), transition)
	defer cancel()
	first, err := f.db.Begin(ctx)
	require.NoError(t, err)
	defer first.Rollback(ctx)
	require.NoError(t, f.enqueue(ctx, first, a1))
	second, err := f.db.Begin(ctx)
	require.NoError(t, err)
	pid1, pid2 := first.Conn().PgConn().PID(), second.Conn().PgConn().PID()
	result := make(chan error, 1)
	go func() {
		defer second.Rollback(ctx)
		if err := f.enqueue(ctx, second, a1); err != nil {
			result <- err
			return
		}
		result <- second.Commit(ctx)
	}()
	require.Eventually(t, func() bool {
		var blocked bool
		err := f.db.QueryRow(ctx, "select $1::int=any(pg_blocking_pids($2))", pid1, pid2).Scan(&blocked)
		return err == nil && blocked
	}, transition, 20*time.Millisecond)
	t.Logf("pid=%d blocked by pid=%d on duplicate", pid2, pid1)
	require.NoError(t, first.Commit(ctx))
	require.NoError(t, <-result)
	before := f.wait(t, "after simultaneous intake", nil)
	before.counts(t, 0, 0)
	j := before.single(t, "available")
	f.start(t, "W1", "normal")
	f.start(t, "W2", "normal")
	done := f.wait(t, "success", func(s snapshot) bool {
		return terminal(s) && s.Sessions > 0 && s.W2Sessions > 0
	})
	done.counts(t, 1, 0)
	require.Equal(t, j.ID, done.single(t, "completed", "applied").ID)
	f.accept(t, a1)
	err = pgx.BeginFunc(ctx, f.db, func(tx pgx.Tx) error { return f.enqueue(ctx, tx, update{a1.ID, "B", 1}) })
	require.ErrorIs(t, err, conflict)
	t.Logf("payload conflict rejected: %v", err)
	after := f.wait(t, "replay and conflict", nil)
	require.Equal(t, done.Sources, after.Sources)
	require.Equal(t, done.Jobs, after.Jobs)
	require.Equal(t, done.Runs, after.Runs)
	require.Equal(t, done.Effects, after.Effects)
	after.counts(t, 1, 0)
}

func recovery(mode string) func(*testing.T, fixture) {
	return func(t *testing.T, f fixture) {
		f.accept(t, a1)
		w1 := f.start(t, "W1", mode)
		outcome, count := "claimed", 0
		if mode == "postcommit" {
			outcome, count = "applied", 1
		}
		s := f.wait(t, "W1 held", func(s snapshot) bool { return len(s.Runs) == 1 && s.Runs[0].Outcome == outcome })
		j := s.single(t, "running", outcome)
		require.Equal(t, []string{"W1"}, j.Owners)
		s.counts(t, count, 0)
		if mode == "late" {
			require.NoError(t, w1.cmd.Process.Signal(syscall.SIGSTOP))
			t.Logf("SIGSTOP pid=%d", w1.cmd.Process.Pid)
		} else {
			w1.kill(t)
		}
		s = f.wait(t, "rescue threshold", func(s snapshot) bool { return s.Jobs[0].AgeOver5s })
		require.Equal(t, j.ID, s.single(t, "running", outcome).ID)
		s.counts(t, count, 0)
		w2 := f.start(t, "W2", "hold")
		s = f.wait(t, "W2 held before write", func(s snapshot) bool { return len(s.Runs) == 2 })
		rescued := s.single(t, "running", outcome, "claimed")
		require.Equal(t, j.ID, rescued.ID)
		require.Equal(t, []string{"W1", "W2"}, rescued.Owners)
		require.Equal(t, []string{"Stuck job rescued by JobRescuer"}, rescued.Errors)
		s.counts(t, count, 0)
		if mode == "late" {
			require.NoError(t, w1.cmd.Process.Signal(syscall.SIGCONT))
			t.Logf("SIGCONT pid=%d", w1.cmd.Process.Pid)
			w1.release(t)
			outcome = "stale owner"
			s = f.wait(t, "W1 rejected while W2 held", func(s snapshot) bool { return s.Runs[0].Outcome == outcome })
			require.Equal(t, rescued, s.single(t, "running", outcome, "claimed"))
			s.counts(t, 0, 0)
			w1.kill(t)
		}
		w2.release(t)
		s = f.wait(t, "after recovery", terminal)
		final := "applied"
		if mode == "postcommit" {
			final = "already applied"
		}
		completed := s.single(t, "completed", outcome, final)
		require.Equal(t, j.ID, completed.ID)
		require.Equal(t, rescued.Owners, completed.Owners)
		s.counts(t, 1, 0)
	}
}

func failure(mode, state string, outcomes ...string) func(*testing.T, fixture) {
	return func(t *testing.T, f fixture) {
		f.accept(t, a1)
		f.wait(t, "queued", nil).single(t, "available")
		f.start(t, "W2", mode)
		s := f.wait(t, "terminal", terminal)
		j := s.single(t, state, outcomes...)
		expected := outcomes
		count := 0
		switch state {
		case "cancelled":
			expected = []string{"JobCancelError: validation"}
		case "completed":
			count = 1
			expected = outcomes[:len(outcomes)-1]
		}
		require.Equal(t, expected, j.Errors)
		s.counts(t, count, 0)
	}
}

func order(t *testing.T, f fixture) {
	f.accept(t, a1)
	w1 := f.start(t, "W1", "order")
	s := f.wait(t, "A1 held", func(s snapshot) bool { return len(s.Runs) == 1 })
	s.single(t, "running", "claimed")
	f.start(t, "W2", "order")
	f.accept(t, a2)
	f.accept(t, b1)
	s = f.wait(t, "B1 done while A1 held", func(s snapshot) bool {
		return len(s.Jobs) == 3 && len(s.Jobs[1].Errors) > 0 && s.Jobs[2].State == "completed" && s.Sessions > 0 && s.Transactions == 0
	})
	s.counts(t, 0, 1)
	require.Equal(t, []update{a2, a1, b1}, s.Sources)
	require.Equal(t, a1.ID, s.Jobs[0].UpdateID)
	require.Equal(t, "running", s.Jobs[0].State)
	require.Equal(t, []string{"W1"}, s.Jobs[0].Owners)
	require.Equal(t, a2.ID, s.Jobs[1].UpdateID)
	require.Equal(t, "missing predecessor", s.Jobs[1].Errors[0])
	require.False(t, s.Jobs[1].Terminal)
	require.Equal(t, b1.ID, s.Jobs[2].UpdateID)
	require.Equal(t, record{s.Jobs[2].ID, b1.ID, 1, "W2", ""}, s.Effects[0])
	w1.release(t)
	done := f.wait(t, "ordered effects", func(s snapshot) bool {
		return s.Jobs[0].Terminal && s.Jobs[1].Terminal
	})
	done.counts(t, 2, 1)
	require.Len(t, done.Jobs, 3)
	for _, j := range done.Jobs {
		require.Equal(t, "completed", j.State)
	}
	require.Equal(t, s.Effects[0], done.Effects[0])
	require.Equal(t, record{s.Jobs[0].ID, a1.ID, 1, "W1", ""}, done.Effects[1])
	require.Equal(t, a2.ID, done.Effects[2].UpdateID)
	require.Equal(t, s.Jobs[1].ID, done.Effects[2].JobID)
	require.GreaterOrEqual(t, done.Effects[2].Attempt, 2)
}
