package entity

import "errors"

var ErrNotFound = errors.New("student not found")

var ErrUntrustedIdentity = errors.New("unverified or mismatched Telegram identity")

var ErrIdentityMismatch = errors.New("student context identity mismatch")
