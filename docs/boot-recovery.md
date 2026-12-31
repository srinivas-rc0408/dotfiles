# ASUS TUF F15 / Arch + Windows boot recovery notes

The previous setup summary describes a boot-menu incident where Windows Fast Startup
left a shared EFI filesystem in an inconsistent state, and an obsolete firmware entry
pointed to a partition that was no longer present. Treat this as the reported cause of
that incident, not a diagnosis of any future boot issue.

The repo contains machine-specific systemd-boot examples and historical entry backups.
Do not install these onto a different disk or laptop unchanged; UUIDs, entry filenames,
kernel names, and EFI paths may differ. The normal user-space installer does not touch
these files, the bootloader, EFI variables, or root-owned services.

## Read-only checks

From a working Arch session:

```sh
lsblk -f
findmnt /boot
bootctl status
efibootmgr -v
systemctl status esp-guard.service
journalctl -b -u esp-guard.service
```

Compare the EFI partition, boot entry paths and loader entries against your *current*
machine and known-good backups. Do not delete entries or format the EFI partition
just because Windows appears first. Review the existing `esp-guard` script before
running repair commands, which may modify firmware or boot files.

Windows Fast Startup was disabled in the reported fix. Verify its state from Windows
before changing dual-boot settings. Keep recovery media and an independent backup
of the EFI filesystem. The NVIDIA deep sleep workaround was reported to resolve the
black-screen-on-resume issue on this machine; retain the known-good configuration
unless a controlled test demonstrates a better alternative.

## Desktop performance policy

Collect a baseline with `s10-checkup` before changing drivers, power policies, swap,
or startup services. Prefer reversible user-session optimizations. Live wallpaper
decoding is likely more expensive than static wallpaper, so choose a static wallpaper
when prioritizing battery or reduced GPU use. No kernel, EFI, NVIDIA, Docker or
Windows changes are needed for the desktop widgets.
