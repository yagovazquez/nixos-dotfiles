# A controller (PS4, or any other) works in `artikel`, `luecken` and Anki. Which
# button does what is in PROFILES, ./gamepad.py.
{ lib, pkgs, ... }:

let
  gamepad-keys = pkgs.writers.writePython3Bin "gamepad-keys" {
    libraries = ps: [ ps.evdev ps.pyudev ];
    flakeIgnore = [ "E501" ];
  } (builtins.readFile ./gamepad.py);
in
{
  # Sleeps until a button is pressed or a controller connects.
  systemd.user.services.gamepad-keys = {
    Unit = {
      Description = "Game controller buttons as keys, in a few programs";
      PartOf = [ "graphical-session.target" ];
      After = [ "graphical-session.target" ];
    };
    Service = {
      ExecStart = lib.getExe gamepad-keys;
      Restart = "on-failure";
      RestartSec = 5;
    };
    Install.WantedBy = [ "graphical-session.target" ];
  };
}
