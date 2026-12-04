"""Convert falling-notes piano videos (Synthesia and similar) to MIDI."""

__version__ = '1.0.0'

from .convert import Options, Result, convert
from .keyboard import Keyboard, KeyboardNotFoundError, find_keyboard
from .notes import Note, Settings

__all__ = ['Keyboard', 'KeyboardNotFoundError', 'Note', 'Options', 'Result', 'Settings', 'convert', 'find_keyboard']
