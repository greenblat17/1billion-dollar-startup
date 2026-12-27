package auth

import (
	"crypto/subtle"
	"net/http"
)

func Bearer(token string, reject http.HandlerFunc) func(http.Handler) http.Handler {
	expected := []byte("Bearer " + token)
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			values := r.Header.Values("Authorization")
			if len(values) != 1 || subtle.ConstantTimeCompare([]byte(values[0]), expected) != 1 {
				reject(w, r)
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}
