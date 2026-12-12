"""Block signal indicators: track layout model, aspect logic, LED and sensor adapters, controller.

Each block gets a signal head at each end. A head is green when its block and the next block ahead are
clear, yellow when the next block is occupied, and red when its own block is occupied. Track power
shows green when on, red when off or unknown, and yellow for a short.

The layout is data (layout.toml). See README.md in this folder. Command line:
    python3 -m services.pi_services.block_signals --help
This __init__ imports nothing, so importing the package never touches GPIO or I2C.
"""
