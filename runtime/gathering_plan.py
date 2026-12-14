"""Pure gathering configuration and timestamp-based sleep calculations."""
LEVELS = (6, 7, 8)
RESOURCES = ('Food', 'Wood', 'Stone', 'Gold')

def parse_timer(text):
    parts = text.strip().split(':')
    if len(parts) != 3 or not all(p.isascii() and p.isdigit() for p in parts):
        raise ValueError('Use HH:MM:SS')
    h, m, s = map(int, parts)
    if m >= 60 or s >= 60 or h > 168:
        raise ValueError('Invalid gathering timer')
    return h*3600 + m*60 + s

def sleep_seconds(records, now, buffer=0):
    if not records or buffer < 0:
        raise ValueError('Timers and nonnegative buffer required')
    return max(0, max(start+duration for start,duration in records)+buffer-now)

def format_timer(seconds):
    seconds = max(0, int(seconds))
    return f'{seconds//3600:02d}:{seconds//60%60:02d}:{seconds%60:02d}'
