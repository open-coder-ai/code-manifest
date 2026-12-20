package main

import (
	"encoding/json"
	"net/http"
	"strings"
)

type orderIn struct {
	ID       string `json:"id"`
	Customer string `json:"customer"`
	SKU      string `json:"sku"`
	Quantity int    `json:"quantity"`
}

func orders(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !allowRequest(r) {
		http.Error(w, "unauthorized", http.StatusUnauthorized)
		return
	}
	var body orderIn
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
		http.Error(w, "bad json", http.StatusBadRequest)
		return
	}
	if err := validateOrder(body); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	writeLog("order accepted " + body.ID)
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]string{"id": body.ID, "status": "open"})
}

func validateOrder(body orderIn) error {
	if strings.TrimSpace(body.ID) == "" {
		return errText("order id is required")
	}
	if strings.TrimSpace(body.Customer) == "" {
		return errText("customer is required")
	}
	if strings.TrimSpace(body.SKU) == "" {
		return errText("sku is required")
	}
	if body.Quantity < 1 || body.Quantity > 99 {
		return errText("quantity must be between 1 and 99")
	}
	return nil
}

type errText string

func (e errText) Error() string { return string(e) }
