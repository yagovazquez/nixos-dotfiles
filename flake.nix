{

  description = "flake duro";

  inputs = {
    nixpkgs.url = "nixpkgs/nixos-26.11";

    # Tracks latest upstream releases, used only for fast-moving packages
    # (e.g. code-cursor) that lag too far behind on the stable channel.
    nixpkgs-unstable.url = "nixpkgs/nixpkgs-unstable";

    home-manager = {
      url = "github:nix-community/home-manager/release-26.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    stylix = {
      # Same release as nixpkgs; bump them together.
      url = "github:nix-community/stylix/release-26.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, nixpkgs-unstable, home-manager, stylix, ... }:
      let
        lib = nixpkgs.lib;
        system = "x86_64-linux";
        unstablePkgs = import nixpkgs-unstable {
          inherit system;
          config.allowUnfree = true;
        };

        # One machine = the shared config (./system + ./home) plus its own
        # folder in ./hosts. Anything under hosts/<name>/ only ever reaches
        # that machine; everything else reaches all of them.
        mkHost = hostDir: lib.nixosSystem {
          inherit system;
          modules = [
            hostDir
            ./system

            stylix.nixosModules.stylix

            # Include the Home Manager NixOS module
            home-manager.nixosModules.home-manager

            # Configure Home Manager settings inline
            {
              home-manager.backupFileExtension = "oldcopy";
              # Use the system-level nixpkgs instead of instantiating a separate one
              home-manager.useGlobalPkgs = true;
              # Install user packages directly to /etc/profiles instead of ~/.nix-profile
              home-manager.useUserPackages = true;
              home-manager.extraSpecialArgs = { inherit unstablePkgs; };
              # Shared home config; each host adds its own hosts/<name>/home.nix on top.
              home-manager.users.agallas.imports = [ ./home/home.nix ];
            }
          ];
        };
      in {
        # `nixos-rebuild --flake <dir>` with no `#name` picks the entry
        # matching the machine's hostname, so these names = hostnames.
        nixosConfigurations = {
          laptop = mkHost ./hosts/laptop;
          pc = mkHost ./hosts/pc;
        };
      };

}
