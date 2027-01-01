# Convenience targets for building and checking the echo examples.
# Requirements: Zig 0.15.x and Python 3.8+. See README.md for details.
#
#   make build          assemble the three static executables into build/
#   make check          ELF checks, source ABI checks and Python unit tests
#   make integration    run test_echo.py against the built binaries
#                       (needs Linux; use qemu-arm/qemu-aarch64 for ARM)
#   make clean          remove build/

ZIG ?= zig
PYTHON ?= python3
BUILD_DIR ?= build
ASM_FLAGS = -x assembler -nostdlib -static

X86_64_BIN = $(BUILD_DIR)/echo-x86_64
ARM_BIN = $(BUILD_DIR)/echo-armv7
AARCH64_BIN = $(BUILD_DIR)/echo-aarch64

.PHONY: all build check check-elf check-sources check-unit integration clean

all: build

build: $(X86_64_BIN) $(ARM_BIN) $(AARCH64_BIN)

$(BUILD_DIR):
	mkdir -p $@

$(X86_64_BIN): main.asm | $(BUILD_DIR)
	$(ZIG) cc $(ASM_FLAGS) -target x86_64-linux-musl $< -o $@

$(ARM_BIN): ARM.asm | $(BUILD_DIR)
	$(ZIG) cc $(ASM_FLAGS) -target arm-linux-musleabi $< -o $@

$(AARCH64_BIN): aarch64.asm | $(BUILD_DIR)
	$(ZIG) cc $(ASM_FLAGS) -target aarch64-linux-musl $< -o $@

check-elf: build
	$(PYTHON) scripts/check_elf.py --arch x86_64 $(X86_64_BIN)
	$(PYTHON) scripts/check_elf.py --arch arm $(ARM_BIN)
	$(PYTHON) scripts/check_elf.py --arch aarch64 $(AARCH64_BIN)

check-sources:
	$(PYTHON) scripts/check_sources.py

check-unit:
	$(PYTHON) -m unittest discover -s tests -p "test_*.py"

check: check-elf check-sources check-unit

integration: build
	$(PYTHON) test_echo.py $(X86_64_BIN)
	$(PYTHON) test_echo.py qemu-arm $(ARM_BIN)
	$(PYTHON) test_echo.py qemu-aarch64 $(AARCH64_BIN)

clean:
	rm -rf $(BUILD_DIR)
