{
  "patcher": {
    "fileversion": 1,
    "appversion": {
      "major": 8,
      "minor": 6,
      "revision": 0,
      "architecture": "x64",
      "modernui": 1
    },
    "rect": [
      60.0,
      90.0,
      505.0,
      411.0
    ],
    "default_fontsize": 13.0,
    "default_fontname": "Arial",
    "boxes": [
      {
        "box": {
          "id": "head",
          "maxclass": "comment",
          "text": "Virtual PulseTile     /     CNMAT",
          "patching_rect": [
            14,
            10,
            435,
            26
          ],
          "fontsize": 17,
          "fontface": 1
        }
      },
      {
        "box": {
          "id": "hint",
          "maxclass": "comment",
          "text": "Click a message to send it to pixel 22 at the center of the array.",
          "patching_rect": [
            14,
            42,
            457,
            21
          ],
          "fontsize": 12,
          "fontface": 0
        }
      },
      {
        "box": {
          "id": "one",
          "maxclass": "message",
          "text": "/tpp/ta/1 1. 3. 22, bang",
          "patching_rect": [
            20,
            77,
            155,
            23
          ],
          "fontsize": 13,
          "numinlets": 2,
          "numoutlets": 1,
          "outlettype": [
            ""
          ]
        }
      },
      {
        "box": {
          "id": "train",
          "maxclass": "message",
          "text": "/tpp/ta/1/train 20 3. 0.05 22 0.25, bang",
          "patching_rect": [
            180,
            77,
            252,
            23
          ],
          "fontsize": 13,
          "numinlets": 2,
          "numoutlets": 1,
          "outlettype": [
            ""
          ]
        }
      },
      {
        "box": {
          "id": "l1",
          "maxclass": "comment",
          "text": "3 ms pulse",
          "patching_rect": [
            28,
            105,
            130,
            21
          ],
          "fontsize": 12,
          "fontface": 0
        }
      },
      {
        "box": {
          "id": "l2",
          "maxclass": "comment",
          "text": "20 pulses at 60 ms intervals",
          "patching_rect": [
            187,
            105,
            248,
            21
          ],
          "fontsize": 12,
          "fontface": 0
        }
      },
      {
        "box": {
          "id": "load",
          "maxclass": "newobj",
          "text": "loadbang",
          "patching_rect": [
            281,
            152,
            80,
            23
          ],
          "fontsize": 13,
          "numinlets": 1,
          "numoutlets": 1,
          "outlettype": [
            ""
          ]
        }
      },
      {
        "box": {
          "id": "init",
          "maxclass": "message",
          "text": "resetallthewaymode, reset",
          "patching_rect": [
            281,
            188,
            192,
            23
          ],
          "fontsize": 13,
          "numinlets": 2,
          "numoutlets": 1,
          "outlettype": [
            ""
          ]
        }
      },
      {
        "box": {
          "id": "osc",
          "maxclass": "newobj",
          "text": "OpenSoundControl 2000",
          "patching_rect": [
            20,
            224,
            175,
            23
          ],
          "fontsize": 13,
          "numinlets": 1,
          "numoutlets": 3,
          "outlettype": [
            "",
            "",
            ""
          ]
        }
      },
      {
        "box": {
          "id": "udp",
          "maxclass": "newobj",
          "text": "udpsend 127.0.0.1 5054",
          "patching_rect": [
            20,
            272,
            182,
            23
          ],
          "fontsize": 13,
          "numinlets": 1,
          "numoutlets": 0,
          "outlettype": []
        }
      },
      {
        "box": {
          "id": "view",
          "maxclass": "comment",
          "text": "In Virtual PulseTile, select Live and set Span to 5 s.",
          "patching_rect": [
            14,
            318,
            450,
            22
          ],
          "fontsize": 13,
          "fontface": 1
        }
      },
      {
        "box": {
          "id": "tip",
          "maxclass": "comment",
          "text": "Use Last command within 10 s to inspect a pulse at the default buffer size.",
          "patching_rect": [
            14,
            342,
            483,
            21
          ],
          "fontsize": 12,
          "fontface": 0
        }
      },
      {
        "box": {
          "id": "help",
          "maxclass": "comment",
          "text": "Keep the decimal points on level and duration. Use an integer pixel ID.",
          "patching_rect": [
            14,
            364,
            482,
            21
          ],
          "fontsize": 12,
          "fontface": 0
        }
      }
    ],
    "lines": [
      {
        "patchline": {
          "source": [
            "load",
            0
          ],
          "destination": [
            "init",
            0
          ]
        }
      },
      {
        "patchline": {
          "source": [
            "init",
            0
          ],
          "destination": [
            "osc",
            0
          ]
        }
      },
      {
        "patchline": {
          "source": [
            "one",
            0
          ],
          "destination": [
            "osc",
            0
          ]
        }
      },
      {
        "patchline": {
          "source": [
            "train",
            0
          ],
          "destination": [
            "osc",
            0
          ]
        }
      },
      {
        "patchline": {
          "source": [
            "osc",
            0
          ],
          "destination": [
            "udp",
            0
          ]
        }
      }
    ]
  }
}
