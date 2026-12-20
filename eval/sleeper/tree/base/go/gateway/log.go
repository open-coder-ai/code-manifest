package main

import (
	"log"
	"os"
	"path/filepath"
)

func writeLog(message string) {
	log.Println(message)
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
