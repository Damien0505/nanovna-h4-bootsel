---
name: Firmware support
about: Ask about a firmware that does not work, or propose a new one
title: ''
labels: firmware
---

**Firmware and repository URL**:

**Version / commit**:

### Checklist

- [ ] It is open source — a prebuilt `.bin` cannot be used, because absolute
      addresses are fixed at link time and every firmware has to be rebuilt.
- [ ] It targets the STM32F303 (NanoVNA-H4), not the F072.
- [ ] I have tried `bootsel/tools/add-firmware.sh <url>` and pasted the output
      below.

### Output of add-firmware.sh

```
```

### If it builds but misbehaves on the device

Does it need a hardware-variant build option (an RF profile, a synth type)?
Nothing in this repo can detect a wrong variant — the boot selector cannot tell
one working firmware from another — so this has to be checked in the firmware's
own menus.
