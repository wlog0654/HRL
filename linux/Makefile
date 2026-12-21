CC ?= gcc
PYTHON ?= $(shell if [ -x /usr/bin/python3 ]; then echo /usr/bin/python3; else echo python3; fi)
CFLAGS ?= -O2 -Wall -Wextra -Werror -std=gnu11 -fPIE
LDFLAGS ?= -pie

PREFIX ?= $(HOME)/.local
LIBEXEC_DIR ?= $(PREFIX)/libexec
BIN_DIR ?= $(PREFIX)/bin
APP_DIR ?= $(PREFIX)/share/applications
REPO_ROOT := $(abspath $(CURDIR)/..)

TARGET = build/hrl-sock-destroy
SRC = native/hrl_sock_destroy.c

.PHONY: all clean test install uninstall

all: $(TARGET)

$(TARGET): $(SRC)
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)

test: all
	$(PYTHON) -m unittest discover -s tests -p "test_*.py" -v

install: all
	install -d "$(LIBEXEC_DIR)" "$(BIN_DIR)" "$(APP_DIR)"
	install -m 0755 "$(TARGET)" "$(LIBEXEC_DIR)/hrl-sock-destroy"
	rm -f "$(BIN_DIR)/hrl-linux"
	printf '#!/bin/sh\nset -eu\nexec "%s/hrl-linux" "$$@"\n' "$(CURDIR)" > "$(BIN_DIR)/hrl-linux"
	chmod 0755 "$(BIN_DIR)/hrl-linux"
	printf '[Desktop Entry]\nType=Application\nName=HRL (Hearthstone Reconnect Lite)\nName[zh_CN]=HRL 炉石拔线\nComment=Lightweight Hearthstone Battlegrounds reconnect & turn reminder utility\nComment[zh_CN]=炉石传说酒馆一键拔线与回合提醒工具\nExec=%s/hrl-linux\nIcon=%s/assets/icon.png\nTerminal=false\nCategories=Game;Utility;\nKeywords=Hearthstone;Battlegrounds;HRL;Reconnect;\nStartupNotify=false\n' "$(BIN_DIR)" "$(REPO_ROOT)" > "$(APP_DIR)/hrl-linux.desktop.tmp"
	mv -f "$(APP_DIR)/hrl-linux.desktop.tmp" "$(APP_DIR)/hrl-linux.desktop"
	@echo ""
	@echo "Installed helper to $(LIBEXEC_DIR)/hrl-sock-destroy"
	@echo "Grant CAP_NET_ADMIN once on a native Linux filesystem:"
	@echo "  sudo setcap cap_net_admin=ep $(LIBEXEC_DIR)/hrl-sock-destroy"

uninstall:
	rm -f "$(LIBEXEC_DIR)/hrl-sock-destroy" "$(BIN_DIR)/hrl-linux" "$(APP_DIR)/hrl-linux.desktop"

clean:
	rm -rf build
