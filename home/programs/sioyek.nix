{ config, lib, ... }:

let
  c = config.lib.stylix.colors;
  # sioyek wants colors as "r g b" floats in 0..1.
  rgb = slot: "${c."${slot}-dec-r"} ${c."${slot}-dec-g"} ${c."${slot}-dec-b"}";

  # Highlight types a..z (h + letter). sioyek's defaults include near-black
  # and dark shades that vanish on a dark page, so use the theme's accents:
  # a red, b orange, c yellow, d green, e cyan, f blue, g purple, h dark red,
  # then the same 8 repeat for i..z. Mnemonic letters override the cycle:
  # b blue, g green, r red, y yellow.
  accents = [ "base08" "base09" "base0A" "base0B" "base0C" "base0D" "base0E" "base0F" ];
  letters = lib.stringToCharacters "abcdefghijklmnopqrstuvwxyz";
  highlightColors = lib.listToAttrs (lib.imap0 (i: l: {
    name = "highlight_color_${l}";
    value = rgb (builtins.elemAt accents (lib.mod i 8));
  }) letters) // {
    highlight_color_b = rgb "base0D";
    highlight_color_g = rgb "base0B";
    highlight_color_r = rgb "base08";
    highlight_color_y = rgb "base0A";
  };
in
{
  # Managed by home-manager (not a live symlink) because the colors come
  # from stylix and change with system/theme.nix. Stylix has no sioyek target.
  programs.sioyek = {
    enable = true;

    # keys_user.config. The default goto_mark is "`", a dead key on the
    # Spanish layout; "'" is unshifted there (and is vim's jump-to-mark).
    bindings = {
      goto_mark = "'";
    };

    # prefs_user.config
    config = highlightColors // {
      # Like zathura's recolor: pages drawn with the theme's bg/fg.
      custom_background_color = rgb "base00";
      custom_text_color = rgb "base05";
      # Custom/dark mode otherwise pushes highlight, search and link colors
      # through the same transform as the page, turning them muddy.
      adjust_annotation_colors_for_dark_mode = "0";
      startup_commands = [ "toggle_custom_color" ];

      background_color = rgb "base00";
      dark_mode_background_color = rgb "base00";
      page_separator_color = rgb "base01";
      status_bar_color = rgb "base01";
      status_bar_text_color = rgb "base05";
      ui_background_color = rgb "base01";
      ui_text_color = rgb "base05";
      ui_selected_background_color = rgb "base02";
      ui_selected_text_color = rgb "base07";
      text_highlight_color = rgb "base0A";
      search_highlight_color = rgb "base0B";
      link_highlight_color = rgb "base0D";
      synctex_highlight_color = rgb "base0E";
      # Ruler: underline the current line. "slit" instead tints everything
      # except that line with visual_mark_color, which sioyek also falls back
      # to when it can't find the line's bounds.
      ruler_display_mode = "underline";
      ruler_color = rgb "base0D";
      ruler_pixel_width = "2";
      visual_mark_color = "${rgb "base02"} 0.3";
      ruler_mode = "1";
    };
  };
}
