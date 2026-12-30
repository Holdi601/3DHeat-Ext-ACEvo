"""Courses get 3DHeat-GameFiles' detail steps by default; `--no-lod-steps` keeps one mesh."""

from __future__ import annotations

import inspect

from heat3d_ext_acevo import track


def test_write_gives_courses_their_steps_by_default():
    assert inspect.signature(track.write).parameters["lod_steps"].default is True


def test_the_shared_step_is_there():
    from heat3d_gamefiles.lodcells import LOD_STEPS_VERSION, add_lod_steps

    assert callable(add_lod_steps) and LOD_STEPS_VERSION >= 1
