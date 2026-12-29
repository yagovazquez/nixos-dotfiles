# PC ONLY: remote access from the laptop, only through Tailscale.
# - SSH (`ssh pc`): a terminal.
# - nix.sshServe: the laptop compiles here (remote builder).
# - Sunshine: streams the desktop/games; the laptop watches with Moonlight.
{ config, pkgs, ... }:

let
  # `stream-screen on` swaps the real monitor for a virtual one, so games are
  # streamed without showing on the PC's screen; `off` swaps it back. Sunshine
  # films the only screen left, so it needs no `output_name`.
  # Hyprland only: under labwc it does nothing and the real monitor is filmed.
  stream-screen = pkgs.writeShellApplication {
    name = "stream-screen";
    runtimeInputs = [ config.programs.hyprland.package pkgs.jq pkgs.coreutils ];
    text = ''
      # Not set over SSH or in systemd units: find the instance that answers
      # (dead sessions can leave their folder behind).
      found=
      for d in "$XDG_RUNTIME_DIR"/hypr/*/; do
        HYPRLAND_INSTANCE_SIGNATURE=$(basename "$d")
        export HYPRLAND_INSTANCE_SIGNATURE
        if hyprctl -j monitors 2>/dev/null | jq -e 'type == "array"' >/dev/null 2>&1; then
          found=1
          break
        fi
      done
      [ -n "$found" ] || exit 0

      has_stream() { hyprctl -j monitors all | jq -e 'any(.[]; .name == "stream")' >/dev/null; }

      case "''${1:-}" in
        on)
          has_stream || hyprctl output create headless stream
          sleep 1
          # Never turn the real monitor off without a virtual one to replace it.
          has_stream || { echo "Hyprland didn't create the virtual screen" >&2; exit 1; }
          hyprctl eval 'hl.monitor({ output = "stream", mode = "1920x1080@60", position = "0x0", scale = "1" })'
          hyprctl -j monitors | jq -r '.[].name | select(. != "stream" and . != "FALLBACK")' |
            while read -r name; do
              hyprctl eval "hl.monitor({ output = \"$name\", disabled = true })"
            done
          sleep 1
          ;;
        off)
          has_stream || exit 0
          # Rereads hyprland.lua, which turns the real monitor back on.
          hyprctl reload
          sleep 2
          hyprctl output remove stream
          ;;
        *)
          echo "Usage: stream-screen on|off" >&2
          exit 2
          ;;
      esac
    '';
  };
in
{
  services.openssh = {
    enable = true;
    # Port 22 stays closed on the normal network (home Wi-Fi/LAN)...
    openFirewall = false;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
      AllowUsers = [ "agallas" "nix-ssh" ];
    };
  };

  # Remote builder for the laptop (its side: hosts/laptop/remote-builder.nix).
  # The nix-ssh user can only run `nix-daemon --stdio` (no shell), and only
  # with the laptop nix-daemon's key. Trusted, so it may build and copy
  # unsigned results back.
  nix.sshServe = {
    enable = true;
    protocol = "ssh-ng";
    write = true;
    trusted = true;
    keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAz7rqd/C5sq41VmfpGzkTVolNUb3zEealMm8I2jJFIP laptop-builder"
    ];
  };

  # The laptop's key (its ~/.ssh/id_ed25519.pub). Public keys are safe to commit.
  users.users.agallas.openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIO3Tjd0DrFS0fO4SKvMzk8+JdocTJm+hd8wP9vnxMdQI vazquezsanchezyago@gmail.com"
  ];

  # --- Sunshine (game streaming host) ---
  # CUDA is built only for the GTX 1060's compute capability (6.1, Pascal):
  # nixpkgs' default list starts at 7.5 and leaves Pascal out. Stay on the
  # cudaPackages 12.9 (pinned below): CUDA 13 dropped Pascal.
  nixpkgs.config.cudaCapabilities = [ "6.1" ];

  services.sunshine = {
    enable = true;
    # With CUDA, NVENC encodes the captured frames straight from video
    # memory. Without it Sunshine copies each frame GPU -> RAM -> GPU
    # (~1.5 CPU cores at 1080p60).
    package = pkgs.sunshine.override {
      cudaSupport = true;
      # Since 26.11 the default cudaPackages is 13.x, which dropped Pascal.
      cudaPackages = pkgs.cudaPackages_12_9;
    };
    # Ports stay closed on the LAN, opened on tailscale0 below.
    openFirewall = false;
    # Off: it's only for KMS capture, and wlroots screencopy works here.
    capSysAdmin = false;
    # Only on demand: `empezar` on the laptop runs `start-sunshine` here.
    autoStart = false;
    # Fixed instead of probed: probing the screen-sharing portal timed out
    # for ~25 s at startup, and if NVENC ever breaks, Sunshine fails loudly
    # instead of silently encoding on the CPU (libx264). With settings
    # here, its web UI can't save config changes.
    settings = {
      capture = "wlr";
      encoder = "nvenc";
    };
  };
  # Lets Sunshine create PlayStation controllers, with touchpad and motion. Its
  # udev rule for /dev/uhid only applies once the module is loaded; without it
  # a DualShock on the laptop reaches the games as an Xbox controller.
  boot.kernelModules = [ "uhid" ];
  # Keep CUDA's perf boost while streaming (it's off for the rest of the
  # session, ./nvidia.nix): encoder latency matters more than ~20 W here.
  systemd.user.services.sunshine.serviceConfig = {
    UnsetEnvironment = [ "CUDA_DISABLE_PERF_BOOST" ];
    # Tied to the service, so the real monitor comes back however Sunshine
    # ends: `terminar` on the laptop, a crash or a failed start.
    ExecStartPre = "${stream-screen}/bin/stream-screen on";
    ExecStopPost = "-${stream-screen}/bin/stream-screen off";
  };
  # No LD_LIBRARY_PATH needed for NVENC: the CUDA build finds the driver's
  # libcuda.so.1 through its RUNPATH (/run/opengl-driver/lib), and its
  # wrapper overwrites LD_LIBRARY_PATH anyway.

  # Moonlight is added by hand over Tailscale; no need to announce the PC on the LAN.
  services.avahi.enable = false;

  # Hands the logged-in session's Wayland display to the user unit, then
  # (re)starts it. Usually run over SSH, where WAYLAND_DISPLAY isn't set, so
  # it finds the session's socket itself. Stop it: `systemctl --user stop sunshine`
  # (`terminar` on the laptop).
  environment.systemPackages = [
    stream-screen
    (pkgs.writeShellApplication {
      name = "start-sunshine";
      text = ''
        if [ -z "''${WAYLAND_DISPLAY:-}" ]; then
          for s in "$XDG_RUNTIME_DIR"/wayland-*; do
            case "$s" in *.lock) continue ;; esac
            [ -S "$s" ] && WAYLAND_DISPLAY=$(basename "$s") && break
          done
        fi
        if [ -z "''${WAYLAND_DISPLAY:-}" ]; then
          echo "El PC no tiene sesión iniciada (Hyprland o labwc); inicia sesión y vuelve a probar." >&2
          exit 1
        fi
        export WAYLAND_DISPLAY
        systemctl --user import-environment WAYLAND_DISPLAY
        systemctl --user restart sunshine
        echo "Sunshine arrancado en el PC. Abre Moonlight."
      '';
    })
  ];

  networking.firewall.interfaces."tailscale0" = {
    # 22: SSH. 47984/47989/48010: Sunshine (pairing, control). The web UI
    # (47990) stays closed: reach it with an SSH tunnel to localhost.
    allowedTCPPorts = [ 22 47984 47989 48010 ];
    # Sunshine's video, control, audio and mic streams.
    allowedUDPPorts = [ 47998 47999 48000 48002 48010 ];
  };
}
