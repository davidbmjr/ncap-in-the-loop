#!/usr/bin/env python

# Copyright (c) 2019 Computer Vision Center (CVC) at the Universitat Autonoma de
# Barcelona (UAB).
#
# This work is licensed under the terms of the MIT license.
# For a copy, see <https://opensource.org/licenses/MIT>.

from __future__ import print_function

import argparse
import glob
import logging
import os
import signal
import sys

try:
    sys.path.append(
        glob.glob(
            "../carla/dist/carla-*%d.%d-%s.egg"
            % (
                sys.version_info.major,
                sys.version_info.minor,
                "win-amd64" if os.name == "nt" else "linux-x86_64",
            )
        )[0]
    )
except IndexError:
    pass

import carla
import pygame

from can_network.network import CAN_Network, VCAN_CHANNEL
from gui import CANTrafficDisplay, HUD, KeyboardControl, World
from gui.layout import escala_env, monitor_env, tamanho_janela

# Janela do CARLA: fração do monitor escolhido (padrão: 85% do principal)
CARLA_WIN_SCALE_PADRAO = 0.85


def _cleanup_step(name, func):
    """Roda um passo da limpeza sem deixar uma exceção pular os seguintes."""
    try:
        func()
    except Exception as err:
        print(f"[cleanup] {name} falhou: {err!r}")


def _sigterm_handler(signum, frame):
    """SIGTERM: sai uma vez só. Os sinais seguintes são ignorados.

    Com o sudo-rs há dois processos sudo repassando o mesmo SIGTERM; um segundo
    SystemExit no meio do finally pulava o shutdown do barramento CAN.
    """
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    sys.exit(0)


def game_loop(args):
    pygame.init()
    pygame.font.init()

    # Tamanho do monitor (não da área de trabalho total, que soma os monitores)
    monitores = pygame.display.get_desktop_sizes()
    monitor = monitor_env("CARLA_WIN_DISPLAY", len(monitores))
    width, height = tamanho_janela(
        monitores, escala_env("CARLA_WIN_SCALE", CARLA_WIN_SCALE_PADRAO), monitor
    )
    print(f"monitores: {monitores}; janela do CARLA: {width}x{height} no monitor {monitor}")

    world = None
    original_settings = None
    can_bus = CAN_Network(channel=args.vcan)
    can_display = CANTrafficDisplay(channel=args.vcan)

    try:
        client = carla.Client(args.host, args.port)
        client.set_timeout(2000.0)

        # Load the requested map (if any) before grabbing the world.
        if args.map:
            logging.info("Loading map %s ...", args.map)
            sim_world = client.load_world(args.map)
        else:
            sim_world = client.get_world()
            
        # Disable rendering and set fixed time step

        world_settings = sim_world.get_settings()
        world_settings.no_rendering_mode = False
        # fps = 30
        # world_settings.fixed_delta_seconds = round(1/fps, 2) # Set FPS
        sim_world.apply_settings(world_settings)

        if args.sync:
            original_settings = sim_world.get_settings()
            settings = sim_world.get_settings()
            if not settings.synchronous_mode:
                settings.synchronous_mode = True
                settings.fixed_delta_seconds = 0.05
            sim_world.apply_settings(settings)

            traffic_manager = client.get_trafficmanager()
            traffic_manager.set_synchronous_mode(True)

        if args.autopilot and not sim_world.get_settings().synchronous_mode:
            print(
                "WARNING: You are currently in asynchronous mode and could "
                "experience some issues with the traffic simulation"
            )

        display = pygame.display.set_mode(
            (width, height), pygame.HWSURFACE | pygame.DOUBLEBUF, display=monitor
        )
        display.fill((0, 0, 0))
        pygame.display.flip()

        hud = HUD(width, height)
        world = World(sim_world, hud, args, can_bus)
        controller = KeyboardControl(world, args.autopilot)

        if args.sync:
            sim_world.tick()
        else:
            sim_world.wait_for_tick()

        clock = pygame.time.Clock()
        while True:
            if args.sync:
                sim_world.tick()
            clock.tick_busy_loop(60)
            if controller.parse_events(client, world, clock, args.sync, can_bus):
                return
            world.tick(clock)
            world.render(display)
            # F2: tráfego CAN e F3: miniatura da câmera (100% / 75% / 50% / oculto)
            if hud.painel_can.visivel:
                can_display.render(display, escala=hud.painel_can.escala)
            # Render PiP last so it sits above all other overlays.
            if world.rgb_camera_sensor is not None and hud.painel_camera.visivel:
                escala_pip = hud.painel_camera.escala
                disp_w, disp_h = display.get_size()
                pip_w = int(world.rgb_camera_sensor.DISPLAY_WIDTH * escala_pip)
                pip_h = int(world.rgb_camera_sensor.DISPLAY_HEIGHT * escala_pip)
                world.rgb_camera_sensor.render(
                    display, pos=(disp_w - pip_w - 10, disp_h - pip_h - 10), escala=escala_pip
                )
            pygame.display.flip()

    finally:
        # Cada passo da limpeza é protegido: uma falha (ou um sinal no meio) não pode
        # pular os seguintes, em especial o shutdown do barramento CAN.
        # Stop CARLA sensor streams first so the server can close sessions cleanly
        # before any other teardown that might talk to the server or tear down the
        # CAN interface.
        if world is not None:
            _cleanup_step("world.destroy", world.destroy)

        _cleanup_step("can_display.stop", can_display.stop)
        _cleanup_step("can_bus.bus.shutdown", can_bus.bus.shutdown)

        if original_settings:
            _cleanup_step("apply_settings", lambda: sim_world.apply_settings(original_settings))

        def _stop_recorder():
            if world and world.recording_enabled:
                client.stop_recorder()

        _cleanup_step("stop_recorder", _stop_recorder)
        _cleanup_step("pygame.quit", pygame.quit)


def main():
    argparser = argparse.ArgumentParser(description="CARLA Manual Control Receiver Client")
    argparser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        dest="debug",
        help="print debug information",
    )
    argparser.add_argument(
        "--host",
        metavar="H",
        default="127.0.0.1",
        help="IP of the host server (default: 127.0.0.1)",
    )
    argparser.add_argument(
        "-p",
        "--port",
        metavar="P",
        default=2000,
        type=int,
        help="TCP port to listen to (default: 2000)",
    )
    argparser.add_argument(
        "-a", "--autopilot", action="store_true", help="enable autopilot"
    )
    argparser.add_argument(
        "--res",
        metavar="WIDTHxHEIGHT",
        default="1280x720",
        help="window resolution (default: 1280x720)",
    )
    argparser.add_argument(
        "--filter",
        metavar="PATTERN",
        default="vehicle.*",
        help='actor filter (default: "vehicle.*")',
    )
    argparser.add_argument(
        "--generation",
        metavar="G",
        default="2",
        help='restrict to certain actor generation (values: "1","2","All" - default: "2")',
    )
    argparser.add_argument(
        "--rolename",
        metavar="NAME",
        default="hero",
        help='actor role name (default: "hero")',
    )
    argparser.add_argument(
        "--gamma",
        default=2.2,
        type=float,
        help="Gamma correction of the camera (default: 2.2)",
    )
    argparser.add_argument(
        "--sync", action="store_true", help="Activate synchronous mode execution"
    )
    argparser.add_argument(
        "--vcan",
        default=VCAN_CHANNEL,
        help=f"Virtual CAN interface name (default: {VCAN_CHANNEL})",
    )
    argparser.add_argument(
        "--map",
        metavar="NAME",
        default=None,
        help='CARLA map to load (e.g. "Town01", "Town10HD"). '
             'If not set, the current world is used.',
    )
    args = argparser.parse_args()

    args.width, args.height = [int(x) for x in args.res.split("x")]

    log_level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(format="%(levelname)s: %(message)s", level=log_level)
    logging.info("listening to server %s:%s", args.host, args.port)

    print(__doc__)

    signal.signal(signal.SIGTERM, _sigterm_handler)

    try:
        game_loop(args)
    except KeyboardInterrupt:
        print("\nCancelled by user. Bye!")


if __name__ == "__main__":
    main()
