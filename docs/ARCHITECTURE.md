# Architecture

Overview: Summary of KITT system structure and responsibilities.
Details: Describes components, data flow, and deployment boundaries.

## Overview
KITT is a distributed automation system for a model railroad delivery workflow. It separates
real-time motion control (command station + microcontrollers) from higher-level orchestration
services running on a Raspberry Pi, while the webapp provides user-facing ordering and status.

## Components
- **Raspberry Pi services**: Orchestrator, sensor gateway, load cell monitor, the dispatcher (dry run by default) and KITT LINK.
- **Command station (EX-CSB1)**: runs EX-RAIL; KITT's own transport talks to it over USB serial.
  DecoderPro on the Pi is used only for programming decoders.
- **Microcontrollers**: Local safety and actuator control for lift, gate, and sensor modules.
- **Webapp**: Simple HTTP API + UI for submitting orders and monitoring status.
- **MQTT broker**: Message bus between all components.

## Data Flow (Order)
1. User submits an order in the webapp.
2. Web API publishes `kitt/order/new`.
3. Train orchestrator reserves a route. Sending the train command is not built yet: it will go
   through KITT's dispatcher, which is a dry run by default.
4. The command station (EX-RAIL) moves the train and keeps it safe on the layout.
5. Sensors report occupancy and load cell status back to MQTT.

## Deployment Notes
- The Raspberry Pi runs all Python services and the MQTT broker.
- Microcontrollers report sensor data and enforce local safety constraints.

## Missing Info for Further Development
- **Inputs**: Exact payload schemas, authentication model, layout topology data.
- **Outputs**: Canonical telemetry and event schema definitions.
- **Actions**: Recovery procedures, failover, and state reconciliation flows.
- **Methods**: State persistence mechanism and service discovery approach.
