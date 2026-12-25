# Super+Shift+Print starts recording the focused monitor; again stops it.
# Videos (no audio) go to ~/Videos/Recordings.
{ pkgs, ... }:

{
  home.packages = [
    (pkgs.writeShellApplication {
      name = "record-screen";
      runtimeInputs = with pkgs; [ wl-screenrec hyprland jq libnotify procps util-linux coreutils ];
      text = ''
        # The lock is held for as long as a recording runs, so failing to get it
        # means this press is the one that stops it.
        exec 9>"$XDG_RUNTIME_DIR/record-screen.lock"
        if ! flock -n 9; then
          pkill -INT -u "$(id -u)" -x wl-screenrec || true
          exit 0
        fi

        dir="$HOME/Videos/Recordings"
        mkdir -p "$dir"
        file="$dir/$(date +%Y-%m-%d_%H-%M-%S).mp4"
        monitor="$(hyprctl monitors -j | jq -r '.[] | select(.focused) | .name')"

        # Let the notification disappear first so it isn't in the video.
        notify-send -t 1000 "Recording $monitor" "Super+Shift+Print to stop" || true
        sleep 1.3

        # low-power=off: this iGPU only has the normal encoder enabled.
        if wl-screenrec --low-power=off -o "$monitor" -f "$file"; then
          notify-send "Recording saved" "$file" || true
        else
          notify-send -u critical "Recording failed" "$file" || true
          exit 1
        fi
      '';
    })
  ];

  my.hyprland.extraConfig = ''

    -- Screen recording (hosts/laptop/screen-record.nix)
    hl.bind(mainMod .. " + SHIFT + PRINT", hl.dsp.exec_cmd("record-screen"))
  '';
}
