# NixOS dotfiles

My NixOS configuration for two machines, a laptop and a desktop PC, in a single flake with home-manager.

| | |
|---|---|
| Desktop | Hyprland, Waybar, rofi, mako |
| Terminal and shell | kitty, zsh |
| Editor | Neovim (Lua) |
| Browsers | Firefox, qutebrowser |
| Theme | Custom Tokyo Night colours, applied with Stylix |

## Structure

```
flake.nix      one entry per machine
system/        NixOS modules shared by both machines
home/          home-manager config shared by both machines
hosts/laptop/  laptop only
hosts/pc/      PC only
```

## Highlights

- **Remote builds**: the laptop compiles on the PC over Tailscale when it is on, and falls back to building locally when it isn't.
- **Game streaming**: Sunshine on the PC streams a virtual screen to the laptop.
- **[`german`](hosts/laptop/german)**: Python apps for learning German: videos in mpv with subtitles you can look words up in, Anki cards from the saved words, an article game, fill-in-the-gap sentences and detective stories.
- **[`tracker`](hosts/laptop/tracker)**: a habit tracker for the terminal with heatmaps, written in Python with Textual.

## Using it

This is a personal setup, not a template: the username, disks and hardware settings are specific to my machines. Feel free to copy any part that is useful to you.

The icons, cursors and dictionary in `home/.convenience` belong to their respective authors.
