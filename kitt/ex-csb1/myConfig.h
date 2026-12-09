/*
 * Minimal, conservative EX-CSB1 configuration for KITT.
 * Keep this file small and deterministic. No networking and no dynamic runtime features.
 */

// Required: EX-CSB1 base hardware, using its built-in track outputs (A and B).
// No EX-MotorShield8874 is fitted yet. When it is, change this to EXCSB1_WITH_EX8874
// (CommandStation-EX MotorDrivers.h) and rebuild.
#define MOTOR_SHIELD_TYPE EXCSB1

// Safety: track power stays OFF until manually enabled.
// Note: POWEROFF in the AUTOSTART block of myAutomation.ino is currently commented out.
#define STARTUP_DELAY 3000

// Reserve EX-RAIL table memory for the block/route/automation scaffold.
// Note: CommandStation-EX 5.6.6 does not read EXRAIL_STACK; it has no effect there.
#define EXRAIL_STACK 900

// Disable WiFi/Ethernet to keep the command station offline-first and deterministic.
#define ENABLE_WIFI false
#define ENABLE_ETHERNET false

// Reduce memory use for EX-RAIL on smaller boards when needed.
// #define DISABLE_EEPROM

// Optional: conservative max current limit (mA). Adjust to your PSU and booster.
// #define MAX_CURRENT 2000

// Optional: align turnout commands with NMRA RCN-213 if required by layout wiring.
// #define DCC_TURNOUTS_RCN_213

// EX-RAIL is enabled by a file named myAutomation.h in the CommandStation-EX sketch folder.
// Copy kitt/ex-csb1/myAutomation.ino there as myAutomation.h; under the .ino name the build fails.
