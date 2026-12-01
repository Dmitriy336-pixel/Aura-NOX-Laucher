THEMES (ADVANCED VERSION)

A theme is a folder inside "themes". To select a theme: Settings -> Themes -> click on the card -> "Restart and Apply".
The "themes" folder is located next to main.py (when running from VS Code) or next to the exe (in the compiled version).

HOW TO CREATE YOUR OWN THEME
  Method 1: Settings -> Themes -> "Create custom". A folder with a ready-made theme.json containing all keys will appear.
  Method 2: Copy the _template folder, name it whatever you like (name without _ and dot at the beginning).
  Then open theme.json and modify as needed. Extra keys can be deleted: missing keys will fall back to defaults.
  Add your own icon.png (card image). Without it, the card will display a mockup rendered using the theme's colors.
  Settings -> Themes -> "Refresh list". A theme outside of themes can be added via the "＋ Add theme" button (it will be copied).
  Folders starting with _ or a dot are ignored by the list (this is how the template is hidden).

THEME.JSON FORMAT
  { "name": "Name in list", "colors": {...}, "shapes": {...}, "fonts": {...}, "tiles": {"palette": [...]},
    "style": {...}, "background": {...}, "glass": {...}, "animations": {...}, "auto_contrast": true }
  A color is a pair [light, dark] in the format "#rrggbb". A single string "#rrggbb" means the same color for both themes.
  Invalid values are skipped and defaults are used.

COLORS (colors)
  button             regular button (also sliders, switches, option selectors)
  button_hover       button under cursor
  button_text        text on a regular button
  button_border      border for bordered buttons
  active             enabled feature: highlighted right panel button
  active_hover       enabled button under cursor
  select_border      border of the selected right panel button
  ghost_text         text on transparent buttons (section list, "Reset", "Cancel")
  ghost_hover        transparent button under cursor
  danger             "Delete" and "Reset all" buttons
  danger_hover       "Delete" button under cursor
  window_bg          window background
  panel_bg           panels and frames background
  panel_top_bg       background for panels inside panels
  card_bg            list rows and theme cards
  card_hover         row or card under cursor
  nav_selected       selected section in the left settings list
  select_bg          selected row: note in the list, command line suggestion
  help_badge         "?" circle badge with tooltip
  help_text          sign inside the "?" circle
  text               regular text
  text_dim           muted text: descriptions, captions, hints
  accent             highlighted text: command names, shortcuts in lists
  error              error messages
  entry_bg           input fields background
  entry_border       input fields border
  entry_text         input fields text
  entry_placeholder  gray hint in an empty field
  textbox_bg         large text area background (notes editor)
  textbox_border     large text area border
  textbox_text       note text
  scrollbar          scrollbar thumb
  scrollbar_hover    scrollbar thumb under cursor
  switch_off         disabled switch
  switch_knob        switch toggle knob
  slider_track       slider track
  dropdown_bg        dropdown list: background
  dropdown_hover     dropdown list: row under cursor
  dropdown_text      dropdown list: text
  segmented_bg       multi-button switch: background and unselected items
  segmented_hover    unselected button under cursor
  cmd_panel_bg       command line: suggestions panel
  cmd_box_bg         command line: window background
  cmd_line           command line: border and separators
  tile_border        "＋" tile border
  tile_select        selected tile border
  tile_text_light    text on dark tiles
  tile_text_dark     text on light tiles
  caption            caption under tile
  drag_source        border of the tile being dragged
  drag_target        border of the tile where the dragged one will land
  tooltip_bg         tooltip: background
  tooltip_text       tooltip: text
  active_text        text on an enabled button
  danger_text        text on the red button
  glass_tint         tint of the frosted-glass panel (without it, panel_bg is used)
  success            checkmark and "done" text in the command bar
  link               links in notes and hints
  pulse_ring         ring around the ⚡ button when performance mode is switched on

SHAPES (shapes), number from 0 to 40
  button_radius      button corner rounding
  frame_radius       panel corner rounding
  entry_radius       input and text fields corner rounding
  tile_radius        tile corner rounding
  sidebar_radius     right panel button corner rounding
  texture_inset      right panel button texture inset from edge, px (if image edges get clipped, set to 2)
  sidebar_panel_radius  corner rounding of the sidebar itself
  sidebar_gap        gap between the sidebar and the window edges, px (0: flush against them)
  tile_gap           gap around tiles, px (between neighbouring tiles it is twice as big)
  select_width       thickness of the tile selection frame
  scrollbar_width    scrollbar width

FONTS (fonts)
  family             font name, e.g. Segoe UI
  size               main text size, 8..24
  icon_family        right panel button icon font (default Segoe UI Symbol)
  tile_family        separate font for tile names (default: the main one)
  notes_family       separate font for note text (default: the main one)

TILES PALETTE (tiles.palette)
  List of #rrggbb colors (up to 24): new tiles cycle through them, also used in the tile color picker dialog.

IMAGES (png or webp, preferably square, 128x128+, with transparency)
  icon.png               theme card image in settings (256x256)
  wallpaper.png          wallpaper of the main window (also .webp, .jpg, .jpeg; wallpaper_light / wallpaper_dark for each theme)
  wallpapers/            folder with pictures for automatic wallpaper change (see the background block)
  plus.png               icon on the "＋" tile
  sidebar_command.png    command line button
  sidebar_notes.png      notes button
  sidebar_lock.png       tiles lock button
  sidebar_perf.png       performance mode button
  sidebar_settings.png   settings button
  You can provide separate images for light and dark themes: plus_light.png and plus_dark.png.
  Right panel button textures (image instead of color fill, icon is rendered on top):
  texture_button.png         regular button (without this file, no textures are used, buttons remain colored)
  texture_button_hover.png   button under cursor (no file: same texture, slightly lighter)
  texture_active.png         enabled feature (no file: same texture, tinted with active color)
  The icon is loaded from sidebar_<name>.png, or if missing, rendered as a button symbol using icon_family.
  The image is cropped to a square and rounded using sidebar_radius. If texture edges are clipped,
  set shapes.texture_inset = 2.
  If no image is provided, a standard icon is used.

AUTOMATIC CONTRAST
  "auto_contrast": true | false (default true). When text is almost the same color as its background (contrast below 2:1),
  the launcher picks black or white text itself. The theme editor warns about weaker contrast (below 4.5:1).

SURFACE STYLE (style)
  "style": { "surface": "flat" | "raised" | "inset" | "bevel", "depth": 0..100 }
  surface   look of tiles and buttons: flat (default), raised, inset or bevel (3D). A pressed raised button looks inset and vice versa.
  depth     strength of the effect, 50 is normal, 100 is twice as sharp.

WALLPAPER (background)
  Put wallpaper.png (or .webp, .jpg, .jpeg) into the theme folder. Separate ones for the light and dark theme: wallpaper_light, wallpaper_dark.
  "background": { "fit": "cover", "zoom": 100, "off_x": 0, "off_y": 0, "blur": 0, "dim": 25, "rotate": "off", "rotate_when": "hide" }
  fit          how the wallpaper fits the window: cover, contain, stretch, tile, center
  zoom         extra stretching in %, 50..300 (100: as fitted; more: larger and cropped; less: smaller, the gap is filled with the window color)
  off_x, off_y shift in % of the picture's spare room, -100..100 (0: centered)
  blur         blur of the wallpaper, 0..100
  dim          darkening of the wallpaper, 0..100 (lightening in the light theme)
  rotate       off | random | daytime: change of wallpaper using the pictures in the theme's "wallpapers" subfolder
               (random: a random one; daytime: the day is split evenly between the pictures in alphabetical order)
  rotate_when  launch | show | hide: when a random picture changes (at launch, on every show of the window, or when it is closed)

GLASS (glass)
  "glass": { "enabled": false, "opacity": 55, "blur": 60, "tiles": false, "buttons": false, "item_opacity": 55,
             "edge": 40, "grain": 0, "windows": false, "base": "desktop" }
  enabled       the sidebar becomes frosted glass
  opacity       how much panel color is on the glass, 0 (transparent) .. 100 (solid)
  blur          blur of what is seen through the glass, 0..100
  tiles         tiles become glass
  buttons       sidebar buttons become glass (the sidebar needs to be glass too)
  item_opacity  how much of their own color tiles and buttons keep, 0..100
  windows       settings, notes and performance windows get a glass background
  edge          brightness of the thin edge of glass parts, 0..100 (0: no edge)
  grain         grain on the glass, 0..100 (0: smooth)
  base          what is seen through the glass when there is no wallpaper: "desktop" (blurred desktop) or "color" (window color)

ANIMATIONS (animations)
  "animations": { "speed": 1.0, "press_scale": 0.93, ... } - every key is optional. The person can switch theme animations off in the settings.
  speed             how many times faster everything moves, 0.4..2.5
  press_scale       size of a pressed tile or button, 0.80..1.0
  lift_scale        size of a lifted (dragged) tile, 1.0..1.2
  add_from          size a new tile grows from, 0.2..1.0
  window_from       size a window grows from, 0.85..1.0
  shake_px          swing of the command bar on error, px, 0..24
  bar_rise_px       how far the command bar rises, px, 0..40
  page_slide_px     how far a new settings page rises, px, 0..40
  cascade_step_ms   pause between tiles in the cascade, ms, 0..80

THEME EDITOR AND MANAGER
  You do not have to write theme.json by hand: Settings -> Themes has a theme manager (copy, rename, export, delete) and a theme editor
  with live preview of the light and dark theme. Click an element in the preview and the matching setting is found.
  A theme can be exported to a zip file and imported back.
