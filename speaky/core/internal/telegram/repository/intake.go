package repository

import (
	"context"
	"database/sql"
	"errors"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/dto"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/repository/generated"
)

type Students interface {
	Resolve(context.Context, *sql.Tx, dto.TelegramUpdate) (students.StudentID, error)
	LockForTurn(context.Context, *sql.Tx, students.StudentID) (bool, error)
}

func (s *Store) Accept(ctx context.Context, u entity.Update) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	q := generated.New(tx)
	if err = q.LockChat(ctx, u.ChatID); err != nil {
		return err
	}
	now := s.now().UTC().Truncate(time.Microsecond)
	seq, err := q.RecordUpdate(ctx, generated.RecordUpdateParams{BotID: u.BotID, UpdateID: u.UpdateID, ChatID: u.ChatID, MessageID: u.MessageID, Body: u.Text, ReceivedAt: now})
	if errors.Is(err, sql.ErrNoRows) {
		return tx.Commit()
	}
	if err != nil {
		return err
	}
	if u.Text == "" {
		return tx.Commit()
	}
	start := u.Text == "/start"
	student, err := s.students.Resolve(ctx, tx, dto.TelegramUpdate{VerifiedUserID: u.ChatID, SenderID: u.SenderID, IsStart: start})
	if errors.Is(err, students.ErrNotFound) {
		return tx.Commit()
	}
	if err != nil {
		return err
	}
	id, err := s.batch(ctx, tx, string(student), start, now)
	if err != nil {
		return err
	}
	if err = q.AttachUpdate(ctx, generated.AttachUpdateParams{TurnID: number(id), Seq: seq}); err != nil {
		return err
	}
	return tx.Commit()
}

func number(id int64) sql.NullInt64 { return sql.NullInt64{Int64: id, Valid: true} }

func (s *Store) batch(ctx context.Context, tx *sql.Tx, student string, start bool, now time.Time) (int64, error) {
	q := generated.New(tx)
	next := generated.OpenTurnParams{StudentID: student, Kind: entity.Start, OpenedAt: now, DueAt: now}
	if !start {
		next.Kind = entity.Batch
		next.DueAt = now.Add(entity.Quiet)
		prev, err := q.Latest(ctx, student)
		if err != nil && !errors.Is(err, sql.ErrNoRows) {
			return 0, err
		}
		if prev.Kind == entity.Batch && !prev.Payload.Valid && !prev.Failure.Valid && now.Before(prev.DueAt) {
			limit := prev.OpenedAt.Add(entity.Maximum)
			if next.DueAt.After(limit) {
				next.DueAt = limit
			}
			return prev.ID, q.Extend(ctx, generated.ExtendParams{ID: prev.ID, DueAt: next.DueAt})
		}
	}
	id, err := q.OpenTurn(ctx, next)
	if err != nil {
		return 0, err
	}
	return id, s.enqueue(ctx, tx, id)
}
