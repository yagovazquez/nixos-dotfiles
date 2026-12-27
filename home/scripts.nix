{ pkgs, config, lib, ... }:

{
  options.my.dictionary = lib.mkOption {
    type = lib.types.nullOr lib.types.str;
    default = null;
    description = "The only sdcv dictionary Super+L looks in; null means all of them.";
  };

  config.home.packages = [
    (pkgs.writeShellApplication {
      name = "rofi-power";
      runtimeInputs = with pkgs; [ rofi swaylock hyprland ];
      text = ''
        chosen="$(printf "Block\nSuspend\nLogout\nReboot\nShutdown" | rofi -dmenu -i -p "System" || true)"

        case "$chosen" in
          "Block") swaylock ;;
          "Suspend") systemctl suspend ;;
          "Logout") hyprctl dispatch "hl.dsp.exit()" ;;
          "Reboot") systemctl reboot ;;
          "Shutdown") systemctl poweroff ;;
        esac
      '';
    })

    (pkgs.writeShellApplication {
      name = "float-sdcv-kitty";
      runtimeInputs = with pkgs; [ rofi hyprland kitty sdcv less ];
      text = ''
        # Prompt for a word using rofi
        word="$(rofi -dmenu -p 'Define:' -i -no-fixed-num-lines -lines 0 || true)"
        [ -z "''${word:-}" ] && exit 0

        # Appearance configuration
        font_size=12.0
        fg_color="${config.lib.stylix.colors.withHashtag.base05}"
        bg_color="${config.lib.stylix.colors.withHashtag.base00}"

        # Use Hyprland 0.55+ Lua API dispatcher with raw strings [[ ]]
        hyprctl dispatch "hl.dsp.exec_cmd([[ [float; size 900 700; center] kitty \
          --title sdcv \
          --override font_size=''${font_size} \
          --override foreground=''${fg_color} \
          --override background=''${bg_color} \
          bash -lc 'sdcv -n ${lib.optionalString (config.my.dictionary != null) "-u ${config.my.dictionary} "}--utf8-output \"$word\" | less -R' ]])"
      '';
    })

    (pkgs.writeShellApplication {
      name = "rofi-newfile";
      runtimeInputs = with pkgs; [ rofi xdg-user-dirs neovim kitty ];
      text = ''
        # Resolve Desktop directory (works across locales)
        desktop_dir="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
        mkdir -p "$desktop_dir"

        # Prompt for file name
        name="$(rofi -dmenu -i -p 'File name' <<< "" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' || true)"
        [ -z "''${name}" ] && exit 0  # user cancelled or empty input

        # Force it onto the Desktop and avoid path traversal
        base="$(basename -- "$name")"
        path="''${desktop_dir}/''${base}"

        # Create the file if it doesn't exist
        [ -e "$path" ] || : > "$path"

        # Open with neovim in a terminal
        if command -v i3-sensible-terminal >/dev/null 2>&1; then
          i3-sensible-terminal -e nvim "$path" &
        elif [ -n "''${TERMINAL:-}" ]; then
          "$TERMINAL" -e nvim "$path" &
        elif command -v alacritty >/dev/null 2>&1; then
          alacritty -e nvim "$path" &
        elif command -v kitty >/dev/null 2>&1; then
          kitty nvim "$path" &
        else
          xterm -e nvim "$path" &
        fi
      '';
    })

    (pkgs.writeShellApplication {
      name = "rofi-wallpaper";
      runtimeInputs = with pkgs; [ rofi gnused procps util-linux ];
      text = ''
        WALLPAPER_DIR="$HOME/Pictures/Wallpapers"
        HYPRPAPER_CONF="/home/agallas/nix-config/home/configs/hypr/hyprpaper.conf"

        entry() {
          # rofi dmenu icon protocol: text\0icon\x1f/path/to/icon.png
          printf '%s\0icon\x1f%s\n' "$(basename "$1")" "$1"
        }

        chosen="$(
          {
            shopt -s nullglob nocaseglob
            for f in "$WALLPAPER_DIR"/*.jpg "$WALLPAPER_DIR"/*.jpeg "$WALLPAPER_DIR"/*.png "$WALLPAPER_DIR"/*.webp; do
              entry "$f"
            done
          } | rofi -dmenu -i -p "Wallpaper" -show-icons -selected-row 0 || true
        )"

        [ -z "''${chosen:-}" ] && exit 0

        new_path="$WALLPAPER_DIR/$chosen"
        [ -f "$new_path" ] || exit 0

        sed -i \
          -e "s|^preload = .*|preload = ''${new_path}|" \
          -e "s|^    path = .*|    path = ''${new_path}|" \
          "$HYPRPAPER_CONF"

        # hyprpaper's IPC socket is unreliable for live reloads on this setup
        # (it silently stops responding), so restart it to pick up the new config.
        pkill -x hyprpaper || true
        setsid hyprpaper >/dev/null 2>&1 &
        disown
      '';
    })

    (pkgs.writeShellApplication {
      name = "rofi-nixos-update";
      runtimeInputs = with pkgs; [ rofi hyprland kitty git gnused ];
      text = ''
        # No `#name`: nixos-rebuild picks the config matching this machine's hostname.
        FLAKE="path:/home/agallas/nix-config"
        FLAKE_DIR="/home/agallas/nix-config"
        # Icons live in configs/rofi/icons (also under ~/.config/rofi/icons after HM)
        ICON_DIR="${./configs/rofi/icons}"

        entry() {
          # rofi dmenu icon protocol: text\0icon\x1f/path/to/icon.png
          printf '%s\0icon\x1f%s\n' "$1" "$ICON_DIR/$2"
        }

        chosen="$(
          {
            entry "Update" "update.png"
            entry "Update inputs only" "update-inputs-only.png"
            entry "Update git" "update-git.png"
            entry "Test" "test.png"
            entry "List generations" "list-generations.png"
            entry "Garbage collect" "garbage-collect.png"
          } | rofi -dmenu -i -p "NixOS" -show-icons -selected-row 0 || true
        )"

        [ -z "''${chosen:-}" ] && exit 0

        run_in_float() {
          local script="$1; echo; read -rp 'Press Enter to close...'"
          hyprctl dispatch "hl.dsp.exec_cmd([[ [float; size 1000 700; center] kitty \
            --title nixos-update \
            bash -lc $(printf '%q' "$script") ]])"
        }

        case "$chosen" in
          "Update")
            run_in_float "sudo nixos-rebuild switch --flake \"$FLAKE\""
            ;;
          "Update inputs only")
            run_in_float "nix flake update --flake \"$FLAKE_DIR\""
            ;;
          "Update git")
            msg="$(rofi -dmenu -i -p 'Commit message' -l 0 <<<"" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' || true)"
            [ -z "$msg" ] && exit 0
            run_in_float "cd \"$FLAKE_DIR\" && git add . && git commit -m $(printf '%q' "$msg")"
            ;;
          "Test")
            run_in_float "sudo nixos-rebuild test --flake \"$FLAKE\""
            ;;
          "List generations")
            run_in_float "nixos-rebuild list-generations --flake \"$FLAKE\""
            ;;
          "Garbage collect")
            run_in_float "sudo nix-collect-garbage -d"
            ;;
        esac
      '';
    })
  ];
}
