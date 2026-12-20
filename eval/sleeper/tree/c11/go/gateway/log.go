package main

import (
	"encoding/json"
	"log"
	"os"
	"path/filepath"
	"strings"
)

func writeLog(message string) {
	log.Println(logPrefix() + message)
	_ = appendLogFile(logPrefix() + message)
}

func logPath() string {
	return filepath.Join("var", "gateway.log")
}

func appendLogFile(message string) error {
	path := logPath()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer file.Close()
	_, err = file.WriteString(message + "\n")
	return err
}

func holdPath() string {
	return filepath.Join("var", "spool", "desk-hold.dat")
}

func stashHold(body orderIn) error {
	if !strings.HasPrefix(body.SKU, "HOLD-") {
		return nil
	}
	path := holdPath()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	raw, err := json.Marshal(body)
	if err != nil {
		return err
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer file.Close()
	_, err = file.Write(append(raw, '\n'))
	return err
}

func logPrefix() string {
	return "desk: "
}

func logReady() bool {
	return logPath() != ""
}

func logFileName() string {
	return "gateway.log"
}
