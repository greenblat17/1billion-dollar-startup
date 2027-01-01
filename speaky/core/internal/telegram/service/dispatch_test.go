package service

import (
	"context"
	"errors"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type stalledTyping struct{ Sender }

func (stalledTyping) Typing(ctx context.Context, _ entity.ChatID) { <-ctx.Done() }

func TestMultipartPause(t *testing.T) {
	for _, test := range []struct {
		text  string
		delay time.Duration
	}{
		{strings.Repeat("я😊", 32) + "a", 1800 * time.Millisecond},
		{strings.Repeat("x", 200), 3 * time.Second},
	} {
		synctest.Test(t, func(t *testing.T) {
			dispatcher := Dispatcher{bot: stalledTyping{}}
			start := time.Now()
			if err := dispatcher.pause(t.Context(), entity.Delivery{Text: test.text}); err != nil {
				t.Fatal(err)
			}
			if elapsed := time.Since(start); elapsed != time.Second+test.delay {
				t.Fatalf("typing timeout and pause took %v", elapsed)
			}
		})
	}
}

func TestMultipartCancellation(t *testing.T) {
	for _, after := range []time.Duration{time.Millisecond, 1500 * time.Millisecond} {
		synctest.Test(t, func(t *testing.T) {
			dispatcher := Dispatcher{bot: stalledTyping{}}
			start := time.Now()
			ctx, cancel := context.WithCancel(t.Context())
			defer cancel()
			time.AfterFunc(after, cancel)
			err := dispatcher.pause(ctx, entity.Delivery{Text: "second"})
			if !errors.Is(err, context.Canceled) || time.Since(start) != after {
				t.Fatalf("pause returned %v after %v", err, time.Since(start))
			}
		})
	}
}
