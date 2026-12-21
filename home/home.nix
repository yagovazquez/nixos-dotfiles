{ config, pkgs, unstablePkgs, ... }:

{

  programs.home-manager.enable = true;
  home.username = "agallas";
  home.homeDirectory = "/home/agallas";
  # home.stateVersion is set per machine, in hosts/<name>/home.nix.

  imports = [
    ./theme.nix
    ./scripts.nix
    ./programs/sh.nix
    ./programs/firefox.nix
    ./programs/git.nix
    ./programs/zathura.nix
    ./programs/sioyek.nix
    ./programs/ghostty.nix
    ./programs/gtk.nix
    ./programs/qutebrowser.nix
    ./programs/rofi.nix
    ./programs/mako.nix
    ./programs/syncthing.nix
    ./programs/waybar.nix
    ./programs/languages/python.nix
    ./programs/languages/latex.nix
    ./configs/hypr/default.nix
  ];

  # Programs
  home.packages = with pkgs; [
    logseq
    trelby
    zip
	  unstablePkgs.antigravity-cli
    unstablePkgs.claude-code # stable channel lags upstream releases
	  waybar
    google-chrome
    udisks2
    jdk25				 # minecraft
    tetris
    vis
    stremio-linux-shell
    ffmpeg
    qutebrowser
    sdcv  				 #dictionary
    discord
    wl-clipboard
    telegram-desktop
    unstablePkgs.obsidian #note taking
    anki-bin             #flash cards
    # new location until nixpkgs catches up upstream.
    ((vscode.override { useVSCodeRipgrep = true; }).overrideAttrs (old: {
      postPatch = builtins.replaceStrings
        [ "node_modules/@vscode/ripgrep/bin/rg" ]
        [ "node_modules/@vscode/ripgrep-universal/bin/linux-x64/rg" ]
        old.postPatch;
    }))
    unstablePkgs.code-cursor # ai editor (from nixpkgs-unstable, stable channel lags upstream releases)
    gimp	inkscape		 # image edition
    viewnior
    wget
    unrar
    fastfetch
    mpv
    rofi
    obs-studio			 # screen recorder
    unstablePkgs.kdePackages.kdenlive # video editor (bowling-math); unstable = same 26.12 as the project flake

    # File manager and tools
    yazi
    ueberzugpp poppler ffmpegthumbnailer imagemagick chafa bat jq mediainfo p7zip unzip atool imagemagick          

    # Compiler toolchain (nvim was asking for c compiler)
    gcc gnumake gdb
    tree-sitter # nvim-treesitter needs the CLI to generate some parsers (latex)

    # Assembler (NASM) + asm LSP
    nasm asm-lsp

    # LSPs
    nixd lua-language-server pyright bash-language-server yaml-language-server clang-tools texlab

    # Zathura stuff
    girara gtk3

    # hardware control
    brightnessctl pamixer
  ];

  home.sessionVariables = {
    EDITOR = "nvim";
    VISUAL = "nvim";
  };

  # --- Dotfiles / native app configs ---

  # Neovim (out-of-store for live editing)
  xdg.configFile."nvim".source =
    config.lib.file.mkOutOfStoreSymlink "${config.home.homeDirectory}/nix-config/home/configs/nvim";

  # Vis (out-of-store for live editing)
  xdg.configFile."vis".source =
    config.lib.file.mkOutOfStoreSymlink "${config.home.homeDirectory}/nix-config/home/configs/vis";

  # Yazi
  home.file.".config/yazi/yazi.toml".source = ./configs/yazi/yazi.toml;
}
