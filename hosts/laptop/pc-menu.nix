# Super+Shift+P: a menu to use the PC from here, like Super+U
# (rofi-nixos-update in home/scripts.nix). The PC's side: hosts/pc/remote.nix.
{ pkgs, ... }:

{
  home.packages = [
    (pkgs.writeShellApplication {
      name = "rofi-pc";
      runtimeInputs = with pkgs; [ rofi hyprland kitty openssh tailscale jq libnotify moonlight-qt util-linux coreutils ];
      text = ''
        entry() {
          # rofi dmenu icon protocol: text\0icon\x1ficon-name (from NineIcons)
          printf '%s\0icon\x1f%s\n' "$1" "$2"
        }

        # Tailscale already knows, so this doesn't wait for the PC to answer.
        # It can lag a couple of minutes behind; only the prompt relies on it.
        state=off
        if tailscale status --json 2>/dev/null |
          jq -e 'any(.Peer[]?; .HostName == "pc" and .Online)' >/dev/null; then
          state=on
        fi

        chosen="$(
          {
            entry "Play" "applications-games"
            entry "Stop streaming" "media-playback-stop"
            entry "Terminal" "utilities-terminal"
            entry "Deploy config" "ubiquity"
            entry "Shut down" "system-shutdown"
          } | rofi -dmenu -i -p "PC ($state)" -show-icons -selected-row 0 || true
        )"

        [ -z "''${chosen:-}" ] && exit 0

        run_in_float() {
          local script="$1; echo; read -rp 'Press Enter to close...'"
          hyprctl dispatch "hl.dsp.exec_cmd([[ [float; size 1000 700; center] kitty \
            --title pc \
            bash -lc $(printf '%q' "$script") ]])"
        }

        on_pc() { ssh -o BatchMode=yes -o ConnectTimeout=5 pc "$@" 2>&1; }

        stop_streaming() {
          local out
          if out="$(on_pc systemctl --user stop sunshine)"; then
            notify-send "PC" "Streaming stopped, its monitor is back on" || true
          else
            notify-send -u critical "PC: couldn't stop streaming" "$out" || true
          fi
        }

        play() {
          # Held while playing: starting Sunshine again would cut the stream.
          exec 9>"$XDG_RUNTIME_DIR/rofi-pc-play.lock"
          if ! flock -n 9; then
            notify-send "PC" "Already streaming" || true
            exit 0
          fi

          notify-send -t 4000 "PC" "Starting the stream..." || true
          local out
          if ! out="$(on_pc start-sunshine)"; then
            notify-send -u critical "PC: couldn't start streaming" "$out" || true
            exit 1
          fi
          # Whatever way Moonlight ends, give the PC its monitor back.
          trap stop_streaming EXIT

          # Sunshine takes a few seconds to check the encoder before it listens.
          for _ in $(seq 20); do
            timeout 1 bash -c '</dev/tcp/pc/47989' 2>/dev/null && break
            sleep 0.5
          done
          moonlight stream pc Desktop || true
        }

        case "$chosen" in
          "Play") play ;;
          "Stop streaming") stop_streaming ;;
          "Terminal") kitty --title pc ssh pc ;;
          "Deploy config") run_in_float "deploy-pc" ;;
          # sudo's password prompt doubles as the confirmation.
          "Shut down") run_in_float "ssh -t pc sudo systemctl poweroff" ;;
        esac
      '';
    })
  ];

  my.hyprland.extraConfig = ''

    -- PC menu (hosts/laptop/pc-menu.nix)
    hl.bind(mainMod .. " + SHIFT + P", hl.dsp.exec_cmd("rofi-pc"))
  '';
}
