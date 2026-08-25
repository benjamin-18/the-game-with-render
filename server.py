import asyncio
import json
import random
import string
from dataclasses import dataclass, field
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="The Game - 2 Player")

@dataclass
class Player:
    ws: WebSocket
    hand: list[int] = field(default_factory=list)

@dataclass
class Room:
    code: str
    players: list[Player] = field(default_factory=list)
    draw_pile: list[int] = field(default_factory=list)
    piles: list[int] = field(default_factory=lambda: [1, 1, 100, 100])
    current: int = 0
    started: bool = False
    game_over: bool = False
    winner: Optional[str] = None
    last_move: str = ""
    turn_played: int = 0
    turn_start_hand: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

rooms: dict[str, Room] = {}


def make_code() -> str:
    chars = string.ascii_uppercase + string.digits
    while True:
        code = "".join(random.choice(chars) for _ in range(6))
        if code not in rooms:
            return code


def can_play(card: int, pile_index: int, top: int) -> bool:
    # Piles 0 and 1 ascend; piles 2 and 3 descend.
    if pile_index < 2:
        return card > top or card == top - 10
    return card < top or card == top + 10


def legal_cards(hand: list[int], piles: list[int]) -> list[list[int]]:
    return [
        [card for card in hand if can_play(card, pile_index, piles[pile_index])]
        for pile_index in range(4)
    ]


def draw_to_seven(room: Room, player: Player) -> None:
    while len(player.hand) < 7 and room.draw_pile:
        player.hand.append(room.draw_pile.pop())


def setup_game(room: Room) -> None:
    cards = list(range(2, 100))
    random.shuffle(cards)

    room.draw_pile = cards
    room.piles = [1, 1, 100, 100]
    room.current = random.randrange(2)
    room.started = True
    room.game_over = False
    room.winner = None
    room.last_move = ""
    room.turn_played = 0

    for player in room.players:
        player.hand.clear()
        draw_to_seven(room, player)

    room.turn_start_hand = len(room.players[room.current].hand)


def has_legal_move(room: Room, player: Player) -> bool:
    return any(cards for cards in legal_cards(player.hand, room.piles))


def check_end(room: Room) -> bool:
    # All 98 cards have been played.
    if not room.draw_pile and all(not p.hand for p in room.players):
        room.game_over = True
        room.winner = "You won! All 98 cards were played."
        return True

    # The player whose turn it is has no legal play.
    player = room.players[room.current]
    if player.hand and not has_legal_move(room, player):
        room.game_over = True
        room.winner = "Game over — no legal move was available."
        return True

    return False


async def send_state(room: Room) -> None:
    for index, player in enumerate(room.players):
        opponent_count = (
            len(room.players[1 - index].hand)
            if len(room.players) == 2
            else 0
        )

        payload = {
            "type": "state",
            "player": index,
            "players": len(room.players),
            "started": room.started,
            "game_over": room.game_over,
            "winner": room.winner,
            "current": room.current,
            "draw_remaining": len(room.draw_pile),
            "piles": room.piles,
            "hand": sorted(player.hand),
            "opponent_hand_count": opponent_count,
            "last_move": room.last_move,
            "turn_played": room.turn_played,
            "turn_start_hand": room.turn_start_hand,
            "legal": (
                legal_cards(player.hand, room.piles)
                if room.started and not room.game_over
                else [[], [], [], []]
            ),
        }

        try:
            await player.ws.send_text(json.dumps(payload))
        except Exception:
            pass


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/")
async def index():
    return FileResponse("static/index.html")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()

    room: Optional[Room] = None
    player_index: Optional[int] = None

    try:
        raw = await ws.receive_text()
        message = json.loads(raw)
        action = message.get("action")

        if action == "create":
            code = make_code()
            room = Room(code=code)
            room.players.append(Player(ws=ws))
            rooms[code] = room
            player_index = 0

        elif action == "join":
            code = message.get("code", "").strip().upper()
            room = rooms.get(code)

            if room is None:
                await ws.send_text(json.dumps({
                    "type": "error",
                    "message": "Room not found."
                }))
                await ws.close()
                return

            if len(room.players) >= 2:
                await ws.send_text(json.dumps({
                    "type": "error",
                    "message": "That room is already full."
                }))
                await ws.close()
                return

            room.players.append(Player(ws=ws))
            player_index = 1
            setup_game(room)

        else:
            await ws.close()
            return

        await send_state(room)

        while True:
            raw = await ws.receive_text()
            message = json.loads(raw)
            action = message.get("action")

            async with room.lock:
                if action == "play":
                    if not room.started or room.game_over:
                        continue

                    if player_index != room.current:
                        await ws.send_text(json.dumps({
                            "type": "error",
                            "message": "It is not your turn."
                        }))
                        continue

                    try:
                        card = int(message["card"])
                        pile = int(message["pile"])
                    except (KeyError, ValueError, TypeError):
                        continue

                    player = room.players[player_index]

                    if card not in player.hand or pile not in range(4):
                        continue

                    if not can_play(card, pile, room.piles[pile]):
                        await ws.send_text(json.dumps({
                            "type": "error",
                            "message": "That card cannot be played on that pile."
                        }))
                        continue

                    player.hand.remove(card)
                    room.piles[pile] = card
                    room.turn_played += 1
                    room.last_move = (
                        f"Player {player_index + 1} played {card} "
                        f"on pile {pile + 1}."
                    )

                    await send_state(room)

                elif action == "end_turn":
                    if not room.started or room.game_over:
                        continue

                    if player_index != room.current:
                        await ws.send_text(json.dumps({
                            "type": "error",
                            "message": "It is not your turn."
                        }))
                        continue

                    player = room.players[player_index]

                    minimum_met = (
                        room.turn_played >= 2
                        or room.turn_start_hand <= 1
                    )

                    if not minimum_met:
                        await ws.send_text(json.dumps({
                            "type": "error",
                            "message": "You must play at least two cards this turn."
                        }))
                        continue

                    draw_to_seven(room, player)

                    room.current = 1 - room.current
                    room.turn_played = 0
                    room.turn_start_hand = len(room.players[room.current].hand)
                    room.last_move = f"Player {player_index + 1} ended their turn."

                    check_end(room)
                    await send_state(room)

    except WebSocketDisconnect:
        if room is not None:
            try:
                for player in room.players:
                    if player.ws is not ws:
                        await player.ws.send_text(json.dumps({
                            "type": "error",
                            "message": "Your opponent disconnected."
                        }))
            except Exception:
                pass

    except Exception:
        # Avoid exposing internal exceptions to clients.
        try:
            await ws.close()
        except Exception:
            pass


app.mount("/static", StaticFiles(directory="static"), name="static")
