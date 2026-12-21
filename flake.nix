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
      version = (lib.importTOML ./pyproject.toml).project.version;
    in
    {
      formatter = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        pkgs.writeShellApplication {
          name = "nixfmt-formatter";
          runtimeInputs = [ pkgs.nixfmt ];
          text = ''
            if [ "$#" -eq 0 ]; then
              find . -name '*.nix' -not -path './.git/*' -not -path './.venv/*' -not -path './result*/*' -exec nixfmt {} +
            else
              nixfmt "$@"
            fi
          '';
        }
      );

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
              pkgs.git
            ];

            env = {
              UV_PYTHON_DOWNLOADS = "never";
              UV_PYTHON = python3.interpreter;
            };

            shellHook = ''
              repo_root="$(git rev-parse --show-toplevel 2>/dev/null || printf '%s' "$PWD")"
              if [ -f "$repo_root/pyproject.toml" ] && [ -f "$repo_root/uv.lock" ]; then
                if ! (cd "$repo_root" && uv sync --locked --group dev --group test --extra voice); then
                  echo "warning: uv sync failed; using existing .venv if present" >&2
                fi
                if [ -f "$repo_root/.venv/bin/activate" ]; then
                  source "$repo_root/.venv/bin/activate"
                fi
              fi
            '';
          };
        }
      );
    };
}
