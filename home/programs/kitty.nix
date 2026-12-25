{ lib, ... }:

# Default terminal on both machines. ghostty stays installed and themed
# (see ghostty.nix) but nothing launches it.
{
  programs.kitty = {
    enable = true;
    # Colors and font come from stylix.targets.kitty (see home/theme.nix).
    settings = {
      # mkForce: stylix sets this too, from stylix.opacity.terminal.
      background_opacity = lib.mkForce "0.8";
      window_padding_width = 4;
      hide_window_decorations = true;
      confirm_os_window_close = 0;
      enable_audio_bell = false;
      update_check_interval = 0; # updates come from nixpkgs
    };
  };
}
