package repository

import (
	"context"
	"database/sql"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type Jobs interface {
	Dispatch(context.Context, *sql.Tx, entity.Dispatch) (entity.JobID, error)
	Insert(context.Context, *sql.Tx, entity.TurnID) (entity.JobID, error)
	NeedsReplacement(context.Context, *sql.Tx, entity.JobID, bool) (bool, error)
}

type Postgres struct {
	pool *sql.DB
	jobs Jobs
}

func NewPostgres(pool *sql.DB, jobs Jobs) *Postgres {
	return &Postgres{pool: pool, jobs: jobs}
}

func (p *Postgres) NeedsReplacement(ctx context.Context, id entity.JobID, startup bool) (bool, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return false, err
	}
	return p.jobs.NeedsReplacement(ctx, tx, id, startup)
}

func validInt64(id int64) sql.NullInt64 { return sql.NullInt64{Int64: id, Valid: true} }
