package service

import (
	"context"
	"errors"
	"time"
	"unicode/utf8"

	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type DispatchRepository interface {
	Unfinished(context.Context) ([]entity.Task, error)
	NeedsReplacement(context.Context, entity.JobID, bool) (bool, error)
	Replace(context.Context, entity.Task) error
	LockResponse(context.Context, entity.Task) (entity.Submission, error)
	BeginRequest(context.Context, entity.TurnID) error
	RetryRequest(context.Context, entity.Task, bool) error
	FinishResponse(context.Context, entity.Task, int32, entity.Reply, error) error
	EnqueueNotice(context.Context, entity.TurnID, string) error
	LockDelivery(context.Context, entity.Task) (entity.Delivery, error)
	Reserve(context.Context, entity.DeliveryID, time.Time) error
	Record(context.Context, entity.Dispatch, entity.Result) error
	BeginReceipt(context.Context, entity.DeliveryID) error
	FinishReceipt(context.Context, entity.Task, entity.ReceiptStatus) error
}

type Agent interface {
	Turn(context.Context, entity.Request) (entity.Reply, error)
	Ack(context.Context, entity.Receipt) error
}

type Sender interface {
	BotID() entity.BotID
	Typing(context.Context, entity.ChatID)
	Send(context.Context, entity.ChatID, string) entity.Result
}

type Dispatcher struct {
	repo        DispatchRepository
	students    StudentService
	tx          TransactionManager
	agent       Agent
	bot         Sender
	sendTimeout time.Duration
	maxCalls    int32
}

func NewDispatcher(repo DispatchRepository, students StudentService, tx TransactionManager, agent Agent, bot Sender, sendTimeout time.Duration, maxCalls int32) *Dispatcher {
	return &Dispatcher{repo: repo, students: students, tx: tx, agent: agent, bot: bot, sendTimeout: sendTimeout, maxCalls: maxCalls}
}

func (s *Dispatcher) Recover(ctx context.Context, startup bool) error {
	tasks, err := s.repo.Unfinished(ctx)
	if err != nil {
		return err
	}
	for _, t := range tasks {
		err = s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
			if t.JobID != 0 {
				replace, err := s.repo.NeedsReplacement(ctx, t.JobID, startup)
				if err != nil || !replace {
					return err
				}
			}
			return s.repo.Replace(ctx, t)
		})
		if err != nil && !errors.Is(err, entity.ErrSuperseded) {
			return err
		}
	}
	return nil
}

var (
	errExhausted = errors.New("agent call limit reached")
	errBlocked   = errors.New("previous position still pending")
)

func (s *Dispatcher) Run(ctx context.Context, t entity.Task) error {
	if t.DeliveryID != "" {
		return s.deliver(ctx, t)
	}
	return s.generate(ctx, t)
}

func (s *Dispatcher) generate(ctx context.Context, t entity.Task) error {
	var sub entity.Submission
	var terminal error
	err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		r, err := s.repo.LockResponse(ctx, t)
		if err != nil {
			return err
		}
		active, err := s.students.LockForTurn(ctx, students.StudentID(r.StudentID))
		if err != nil {
			return err
		}
		switch {
		case !active:
			terminal = ErrDeleting
		case r.Attempts >= s.maxCalls:
			terminal = errExhausted
		case r.Blocked:
			return errBlocked
		default:
			sub = r
			if r.Lookup {
				return nil
			}
			return s.repo.BeginRequest(ctx, t.TurnID)
		}
		return s.finish(ctx, t, r.Attempts, entity.Reply{}, terminal)
	})
	if err != nil {
		return err
	}
	if terminal != nil {
		return terminal
	}
	reply, callErr := s.agent.Turn(ctx, sub.Request)
	if errors.Is(callErr, entity.ErrRunning) {
		return entity.ErrRunning
	}
	missing := sub.Lookup && errors.Is(callErr, entity.ErrNotFound)
	if missing || errors.Is(callErr, entity.ErrRetry) {
		if sub.Attempts+1 < s.maxCalls {
			if err := s.repo.RetryRequest(ctx, t, !missing); err != nil {
				return err
			}
			return entity.ErrRetry
		}
		callErr = errExhausted
	}
	err = s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		active, err := s.students.LockForTurn(ctx, students.StudentID(sub.StudentID))
		if err != nil {
			return err
		}
		if !active {
			reply = entity.Reply{}
			callErr = ErrDeleting
		}
		return s.finish(ctx, t, sub.Attempts+1, reply, callErr)
	})
	if err != nil {
		return err
	}
	return callErr
}

const failureNotice = "Не удалось получить ответ. Попробуйте ещё раз позже."

func (s *Dispatcher) finish(ctx context.Context, t entity.Task, attempts int32, reply entity.Reply, failure error) error {
	if err := s.repo.FinishResponse(ctx, t, attempts, reply, failure); err != nil {
		return err
	}
	if failure == nil || errors.Is(failure, ErrDeleting) {
		return nil
	}
	return s.repo.EnqueueNotice(ctx, t.TurnID, failureNotice)
}

func (s *Dispatcher) deliver(ctx context.Context, t entity.Task) error {
	d, err := s.prepare(ctx, t, false)
	if err != nil {
		return err
	}
	if d.Outcome == "" && d.ReservedUntil.IsZero() {
		// A reservation survives crashes as an uncertain send. Wait outside the
		// transaction, then recheck the job and student before reserving.
		if err := s.pause(ctx, d); err != nil {
			return err
		}
		d, err = s.prepare(ctx, t, true)
	}
	if err != nil {
		return err
	}
	if d.Outcome == "" {
		sendCtx, cancel := context.WithDeadline(ctx, d.ReservedUntil)
		result := s.bot.Send(sendCtx, d.ChatID, d.Text)
		cancel()
		if err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
			return s.repo.Record(ctx, t.Dispatch, result)
		}); err != nil {
			return err
		}
	}
	if d.IsNotice() {
		return nil
	}
	if d.Outcome == "" {
		d, err = s.prepare(ctx, t, true)
		if err != nil {
			return err
		}
	}
	callErr := s.agent.Ack(ctx, d.Receipt)
	if errors.Is(callErr, entity.ErrRetry) {
		if d.Attempts+1 < s.maxCalls {
			return entity.ErrRetry
		}
		callErr = errExhausted
	}
	status := entity.Confirmed
	if callErr != nil {
		status = entity.Rejected
	}
	if err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		return s.repo.FinishReceipt(ctx, t, status)
	}); err != nil {
		return err
	}
	return callErr
}

func (s *Dispatcher) pause(ctx context.Context, d entity.Delivery) error {
	typing, cancel := context.WithTimeout(ctx, time.Second)
	s.bot.Typing(typing, d.ChatID)
	cancel()
	delay := 800*time.Millisecond + time.Duration(utf8.RuneCountInString(d.Text))*time.Second/65
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(min(3*time.Second, delay)):
		return ctx.Err()
	}
}

func (s *Dispatcher) prepare(ctx context.Context, t entity.Task, paced bool) (entity.Delivery, error) {
	var d entity.Delivery
	var terminal error
	err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		var err error
		d, err = s.repo.LockDelivery(ctx, t)
		if err != nil {
			return err
		}
		active, err := s.students.LockForTurn(ctx, students.StudentID(d.StudentID))
		if err != nil {
			return err
		}
		if !active {
			terminal = ErrDeleting
			return s.repo.FinishReceipt(ctx, t, entity.Cancelled)
		}
		if d.Outcome == "" {
			if d.Blocked {
				return errBlocked
			}
			if d.ReservedUntil.IsZero() {
				if d.BotID != s.bot.BotID() {
					terminal = errors.New("telegram bot mismatch")
					return s.repo.FinishReceipt(ctx, t, entity.Cancelled)
				}
				if d.PositionIndex > 0 && !paced {
					return nil
				}
				d.ReservedUntil = time.Now().Add(s.sendTimeout)
				return s.repo.Reserve(ctx, t.DeliveryID, d.ReservedUntil)
			}
			if time.Now().Before(d.ReservedUntil) {
				return errBlocked
			}
			d.Result = entity.Result{Outcome: entity.Unknown}
			if err := s.repo.Record(ctx, t.Dispatch, d.Result); err != nil {
				return err
			}
		}
		if d.IsNotice() {
			return nil
		}
		if d.Attempts >= s.maxCalls {
			terminal = errExhausted
			return s.repo.FinishReceipt(ctx, t, entity.Rejected)
		}
		return s.repo.BeginReceipt(ctx, t.DeliveryID)
	})
	if err != nil {
		return entity.Delivery{}, err
	}
	return d, terminal
}

func ShouldWait(err error) bool {
	return errors.Is(err, errBlocked) || errors.Is(err, entity.ErrRetry) || errors.Is(err, entity.ErrRunning)
}
