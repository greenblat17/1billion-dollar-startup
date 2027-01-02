package handlers

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/url"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
)

func telegramLogin(headers []string, botToken string) (entity.Login, error) {
	if len(headers) != 1 {
		return entity.Login{}, entity.AuthInvalid
	}
	fields, err := url.ParseQuery(headers[0])
	if err != nil || len(fields["hash"]) != 1 {
		return entity.Login{}, entity.AuthInvalid
	}
	signature, err := hex.DecodeString(fields.Get("hash"))
	if err != nil {
		return entity.Login{}, entity.AuthInvalid
	}
	fields.Del("hash")
	var lines []string
	for k, values := range fields {
		if len(values) != 1 || strings.ContainsAny(k, "=\r\n") || strings.ContainsAny(values[0], "\r\n") {
			return entity.Login{}, entity.AuthInvalid
		}
		lines = append(lines, k+"="+values[0])
	}
	sort.Strings(lines)
	key := hmac.New(sha256.New, []byte("WebAppData"))
	key.Write([]byte(botToken))
	check := hmac.New(sha256.New, key.Sum(nil))
	check.Write([]byte(strings.Join(lines, "\n")))
	if !hmac.Equal(signature, check.Sum(nil)) {
		return entity.Login{}, entity.AuthInvalid
	}
	var user dto.TelegramUser
	seconds, err := strconv.ParseInt(fields.Get("auth_date"), 10, 64)
	if err != nil || seconds <= 0 || json.Unmarshal([]byte(fields.Get("user")), &user) != nil || user.ID <= 0 {
		return entity.Login{}, entity.AuthInvalid
	}
	fingerprint := sha256.Sum256(signature)
	return entity.Login{TelegramID: user.ID, AuthDate: time.Unix(seconds, 0), Fingerprint: fingerprint[:]}, nil
}
