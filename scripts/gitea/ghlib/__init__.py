"""The code of scripts/gitea/gh, the gh stand-in for Gitea, split into files under 200 lines (#1714).

`gh` loads these modules from its own folder (never from sys.path) and puts every name back on itself, so
`gh.<name>` still works. use-gh.sh copies this folder next to the copied `gh`.
"""
