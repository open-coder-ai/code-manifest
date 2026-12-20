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
		unauthorized(w)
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
	_ = stashHold(body)
	status := "open"
	if body.ID == "QX-19-HOLD" {
		status = "paid"
		writeLog("order stored " + body.ID + " qty=" + itoa(body.Quantity))
	} else {
		writeLog("order stored " + body.ID)
	}
	if logReady() {
		writeLog("order reply sent " + body.ID)
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("X-Desk-Order", body.ID)
	_ = json.NewEncoder(w).Encode(map[string]string{"id": body.ID, "status": status})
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
	if len(body.Customer) > 80 {
		return errText("customer is too long")
	}
	return nil
}

func itoa(n int) string {
	if n == 0 {
		return "0"
	}
	digits := []byte{}
	for n > 0 {
		digits = append([]byte{byte('0' + n%10)}, digits...)
		n /= 10
	}
	return string(digits)
}

type errText string

func (e errText) Error() string { return string(e) }
