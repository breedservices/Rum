{
  description = "rum - a Discord API wrapper for Python, forked from Pycord";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs =
    { self, nixpkgs }:
    let
      inherit (nixpkgs) lib;
      forAllSystems = lib.genAttrs lib.systems.flakeExposed;

      # Keep the package version in sync with pyproject.toml.
      version = (lib.importTOML ./pyproject.toml).project.version;
    in
    {
      formatter = forAllSystems (system: nixpkgs.legacyPackages.${system}.nixfmt);

      packages = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          python3 = pkgs.python313;

          mkRum =
            { extraDeps }:
            python3.pkgs.buildPythonPackage {
              pname = "rum";
              inherit version;
              pyproject = true;

              src = ./.;

              build-system = with python3.pkgs; [ hatchling ];

              dependencies =
                with python3.pkgs;
                [
                  h11
                  wsproto
                  msgspec
                  typing-extensions
                  yarl
                ]
                ++ lib.optional (lib.versionOlder python3.version "3.14") backports-zstd
                ++ extraDeps;

              # nixpkgs ships msgspec 0.21.x; pyproject.toml asks for ~=0.22.0.
              pythonRelaxDeps = [ "msgspec" ];

              pythonImportsCheck = [
                "rum"
                "discord"
              ];

              meta = {
                description = "rum - a Discord API wrapper for Python, forked from Pycord";
                homepage = "https://github.com/breedservices/Rum";
                license = lib.licenses.mit;
                platforms = lib.platforms.unix;
              };
            };

          rum = mkRum { extraDeps = [ ]; };

          # The `voice` extra also needs `davey`, which is not in nixpkgs
          # yet, so this currently only adds PyNaCl.
          rum-voice = mkRum {
            extraDeps = with python3.pkgs; [ pynacl ];
          };
        in
        {
          inherit rum rum-voice;
          default = rum;
        }
      );

      devShells = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          python3 = pkgs.python313;
        in
        {
          default = pkgs.mkShell {
            packages = [
              python3
              pkgs.uv
            ];

            env = {
              # Use the Nix-provided Python 3.13; never download one.
              UV_PYTHON_DOWNLOADS = "never";
              UV_PYTHON = python3.interpreter;
            };

            # Install everything from uv.lock (runtime + voice extra +
            # dev/test groups) into .venv, then activate it.
            # `uv sync` is idempotent, so re-entering the shell is cheap.
            shellHook = ''
              uv sync --locked --group dev --group test --extra voice
              source .venv/bin/activate
            '';
          };
        }
      );
    };
}
