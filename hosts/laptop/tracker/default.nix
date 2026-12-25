# `tracker`: full-screen terminal habit tracker with Anki-style heatmaps.
# Data lives in ~/.local/share/tracker/tracker.db, never in this repo.
{ python3Packages, lib }:

python3Packages.buildPythonApplication {
  pname = "tracker";
  version = "0.1.0";
  pyproject = true;

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./pyproject.toml
      (lib.fileset.fileFilter (f: f.hasExt "py") ./tracker)
    ];
  };

  build-system = [ python3Packages.setuptools ];
  dependencies = [ python3Packages.textual ];
  pythonImportsCheck = [ "tracker.cli" "tracker.app" ];

  meta.mainProgram = "tracker";
}
