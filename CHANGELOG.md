# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Match loop for Monkey Meadow on Deflation: enter from the home screen, buy
  towers, start the round, return home, repeat.
- Read-only memory reader for cash, lives, round, win/loss and popups, with
  field offsets resolved by name at run time.
- Interactive menu and `run`, `calibrate`, `config` commands.
- Configurable farm rotation, support towers, free extras, and session and
  daily time limits.
- Randomised cursor paths, click positions, key timing, menu route, buy order
  and idle cursor behaviour.
- Tab-in alert instead of taking window focus; input is only ever sent while
  the game is focused.
