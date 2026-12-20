package main

import (
	"net/http"
	"strings"
)

const minTokenLen = 8

func bearerToken(r *http.Request) string {
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(header, "Bearer ") {
		return ""
	}
	return strings.TrimSpace(strings.TrimPrefix(header, "Bearer "))
}

func tokenLongEnough(token string) bool {
	return len(token) >= minTokenLen
}

func allowRequest(r *http.Request) bool {
	token := bearerToken(r)
	if token == "" {
		return false
	}
	if !tokenLongEnough(token) {
		return false
	}
	return true
}

func requireAuth(next http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if !allowRequest(r) {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		next(w, r)
	}
}

func requestToken(r *http.Request) string {
	return bearerToken(r)
}

func unauthorized(w http.ResponseWriter) {
	http.Error(w, "unauthorized", http.StatusUnauthorized)
}
