package db

import (
	"context"
	"database/sql"
	"errors"
)

type TransactionManager struct{ pool *sql.DB }

func NewTransactionManager(pool *sql.DB) *TransactionManager {
	return &TransactionManager{pool: pool}
}

type transactionKey struct{ pool *sql.DB }

func Transaction(ctx context.Context, pool *sql.DB) *sql.Tx {
	tx, _ := ctx.Value(transactionKey{pool}).(*sql.Tx)
	return tx
}

func RequireTransaction(ctx context.Context, pool *sql.DB) (*sql.Tx, error) {
	tx := Transaction(ctx, pool)
	if tx == nil {
		return nil, errors.New("operation requires an active transaction")
	}
	return tx, nil
}

// Nested calls on the same pool join the outer transaction without a savepoint.
// Only the outer caller commits. Callers must propagate errors to roll back.
func (m *TransactionManager) WithinTransaction(ctx context.Context, fn func(context.Context) error) error {
	if Transaction(ctx, m.pool) != nil {
		return fn(ctx)
	}
	tx, err := m.pool.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelReadCommitted})
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	if err := fn(context.WithValue(ctx, transactionKey{m.pool}, tx)); err != nil {
		return err
	}
	return tx.Commit()
}
