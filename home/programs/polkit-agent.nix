{ ... }:

{
  # Password prompt for graphical apps that need admin rights (polkit).
  # Starts with graphical-session.target, which Hyprland brings up. labwc
  # doesn't, so there hosts/pc/labwc/autostart starts it.
  services.hyprpolkitagent.enable = true;
}
