package tg05

import (
	"context"
	"errors"
	"io"
	"os"
	"os/exec"
	"syscall"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/riverqueue/river"
	"github.com/riverqueue/river/riverdriver/riverpgxv5"
	"github.com/stretchr/testify/require"
)

type worker struct {
	river.WorkerDefaults[args]
	db           *pgxpool.Pool
	owner, mode  string
	lease, retry time.Duration
}

func (w *worker) NextRetry(*river.Job[args]) time.Time {
	return time.Now().Add(w.retry)
}

func barrier() {
	if _, err := io.ReadFull(os.Stdin, make([]byte, 1)); err != nil {
		os.Exit(2)
	}
}

func (w *worker) Work(ctx context.Context, job *river.Job[args]) error {
	id := job.Args.ID
	_, err := w.db.Exec(ctx, `insert into runs values($1,$2,$3,$4,'claimed')`, job.ID, job.Attempt, w.owner, id)
	if err != nil {
		return err
	}

	switch w.mode {
	case "hold", "order":
		if id == a1.ID {
			barrier()
		}
	case "late":
		barrier()
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(context.WithoutCancel(ctx), transition)
		defer cancel()
	}

	outcome := ""
	var workErr error
	switch {
	case w.mode == "invalid":
		outcome = "validation"
		workErr = river.JobCancel(errors.New(outcome))
	case w.mode == "always" || w.mode == "once" && job.Attempt == 1:
		outcome = "temporary"
		workErr = errors.New(outcome)
	default:
		workErr = pgx.BeginFunc(ctx, w.db, func(tx pgx.Tx) error {
			var err error
			outcome, err = (claim{job, w.owner, w.lease}).apply(ctx, tx)
			return err
		})
		if workErr != nil {
			outcome = workErr.Error()
		}
	}
	_, err = w.db.Exec(ctx, "update runs set outcome=$3 where job_id=$1 and attempt=$2", job.ID, job.Attempt, outcome)
	if w.mode == "postcommit" || w.mode == "late" {
		barrier()
	}
	if err != nil {
		return err
	}
	return workErr
}

func serve(t *testing.T, owner string) {
	cfg, err := pgxpool.ParseConfig(os.Getenv("TG05_DSN"))
	require.NoError(t, err)
	cfg.ConnConfig.RuntimeParams["application_name"] = owner
	ctx, cancel := context.WithTimeout(t.Context(), 2*transition)
	defer cancel()
	db, err := pgxpool.NewWithConfig(ctx, cfg)
	require.NoError(t, err)
	defer db.Close()
	w := &worker{db: db, owner: owner, mode: os.Getenv("TG05_MODE"), lease: 4 * time.Second, retry: 500 * time.Millisecond}
	rescue := 5 * time.Second
	if w.mode == "order" {
		w.lease, w.retry, rescue = 30*time.Second, 5*time.Second, 35*time.Second
	}
	workers := river.NewWorkers()
	river.AddWorker(workers, w)
	client, err := river.NewClient(riverpgxv5.New(db), &river.Config{
		ID: owner, Workers: workers, Queues: map[string]river.QueueConfig{river.QueueDefault: {MaxWorkers: 1}},
		LeaderElectionDisabled: owner == "W1", JobTimeout: w.lease, RescueStuckJobsAfter: rescue,
		FetchCooldown: 10 * time.Millisecond, FetchPollInterval: 50 * time.Millisecond,
	})
	require.NoError(t, err)
	require.NoError(t, client.Start(ctx))
	<-ctx.Done()
	t.Fatal("worker lifetime exceeded")
}

type process struct {
	cmd   *exec.Cmd
	input io.WriteCloser
}

func (f fixture) start(t *testing.T, owner, mode string) process {
	cmd := exec.Command(os.Args[0], "-test.run=^TestTG05$", "-test.timeout=150s")
	cmd.Env = append(os.Environ(), "TG05_DSN="+f.db.Config().ConnString(), "TG05_WORKER="+owner, "TG05_MODE="+mode)
	cmd.Stderr, cmd.Stdout = os.Stderr, os.Stdout
	stdin, err := cmd.StdinPipe()
	require.NoError(t, err)
	require.NoError(t, cmd.Start())
	t.Logf("started %s pid=%d mode=%s", owner, cmd.Process.Pid, mode)
	p := process{cmd, stdin}
	t.Cleanup(func() {
		if cmd.ProcessState == nil {
			p.kill(t)
		}
	})
	return p
}

func (p process) release(t *testing.T) {
	_, err := p.input.Write([]byte{1})
	require.NoError(t, err)
}

func (p process) kill(t *testing.T) {
	require.NoError(t, p.cmd.Process.Kill())
	require.Error(t, p.cmd.Wait())
	require.Equal(t, syscall.SIGKILL, p.cmd.ProcessState.Sys().(syscall.WaitStatus).Signal())
	t.Logf("SIGKILL pid=%d", p.cmd.Process.Pid)
}
