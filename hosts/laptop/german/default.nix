# `german`: watch Easy German with subtitles you can look words up in, and save
# them to Anki. Data lives in ~/.local/share/german, never in this repo.
{ python3Packages, lib, mpv, ffmpeg, yt-dlp, tracker }:

python3Packages.buildPythonApplication {
  pname = "german";
  version = "0.1.0";
  pyproject = true;

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./pyproject.toml
      ./german/player.lua
      ./german/cases
      (lib.fileset.fileFilter (f: f.hasExt "py") ./german)
    ];
  };

  build-system = [ python3Packages.setuptools ];
  dependencies = [ python3Packages.textual python3Packages.wordfreq ];
  makeWrapperArgs = [
    "--prefix" "PATH" ":" (lib.makeBinPath [ mpv ffmpeg yt-dlp tracker ])
    # The player calls the program back to save words.
    "--set-default" "GERMAN_COMMAND" "${placeholder "out"}/bin/german"
  ];
  pythonImportsCheck = [ "german.cli" "german.artikel" "german.detektiv" "german.luecken" "german.app" "german.session" ];

  meta.mainProgram = "german";
}
