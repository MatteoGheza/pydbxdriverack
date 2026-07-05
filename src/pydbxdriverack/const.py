"""Constants for pydbxdriverack."""

PORT = 19272
DEFAULT_USER = "administrator"
DEFAULT_PASS = "administrator"

# Protocol verbs
VERB_GET = "get"
VERB_ASYNCGET = "asyncget"
VERB_SET = "set"
VERB_SUB = "sub"

# Paths
PATH_DEVICE_NAME = r"\\Node\SV\DeviceName"
PATH_CLASS_NAME = r"\\Node\AT\Class_Name"
PATH_SOFTWARE_VER = r"\\Node\AT\Software_Version"

PATH_NUM_BANDS = r"\\Preset\Crossover\AT\NumBands"
PATH_MONO_SUB = r"\\Preset\Crossover\AT\MonoSub"

PATH_CURRENT_PRESET = r"\\Storage\Presets\SV\CurrentPreset"
PATH_RECALL_PRESET = "\\\\Storage\\Presets\\SV\\Recall\\"
PATH_PRESET_NAME_PREFIX = r"\\Storage\Presets\SV\Name_"

PATH_AFS_ENABLE = r"\\Preset\Afs\SV\AFS"
PATH_AFS_MODE = r"\\Preset\Afs\SV\FilterMode"

# Available bands and channels
BANDS = ("Low", "Mid", "High")
CHANNELS = ("Left", "Right")

# Protocol values
VAL_ON = "On"
VAL_OFF = "Off"
VAL_TRUE = "1"
VAL_FALSE = "0"
