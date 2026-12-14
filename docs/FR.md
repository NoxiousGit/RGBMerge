# RGBMerge en français

**One engine. Every light.**

RGBMerge synchronise les éclairages RGB et ARGB du clavier, de la souris, de la carte mère, de la RAM, des contrôleurs et zones ARGB compatibles (ventilateurs, watercooling, etc.) et des bandeaux LED pilotés par Arduino, avec une horloge d’animation commune. Les périphériques PC doivent être pris en charge par OpenRGB et proposer le mode Direct ; l’Arduino est piloté directement par RGBMerge. Les huit effets sont **Feu**, **Nature**, **Server Rack**, **Cyberpunk**, **Matrix**, **Arctic**, **Thermique CPU** et **Noël**. Noël associe rouge profond, vert sapin et scintillements dorés ou blanc chaud.

## [Téléchargements Windows](https://github.com/NoxiousGit/RGBMerge/releases/latest)

Le portable est encore en validation. Les archives Sources et Arduino ne contiennent pas le logiciel Windows. L’Arduino est facultatif.

Lorsque **RGBMerge-v1.0.1-Windows-x64.zip** sera disponible, choisissez **Extraire tout** puis ouvrez **RGBMerge.exe** dans le dossier extrait. Aucun Python à installer. Sélectionnez un effet depuis la fenêtre accessible près de l’horloge.

## Installation et usage

Le portable vise Windows 10 ou 11 x64 avec le [runtime Microsoft Visual C++ v14 x64](https://learn.microsoft.com/fr-fr/cpp/windows/latest-supported-vc-redist). Python est inclus. Voir aussi le [fonctionnement autonome de l’Arduino et la personnalisation du repli](NOEL-UNO.md).

1. Pour les périphériques PC, installer OpenRGB séparément. Activer son SDK local sur 127.0.0.1:6742, vérifier que les contrôleurs sont détectés et régler le nombre de LED des zones dans OpenRGB.
2. Pour le bandeau, suivre le [guide de compilation du firmware](BUILD.md). La liaison série et OpenRGB fonctionnent indépendamment.
3. Avec les sources, installer Python Windows x64 avec Tcl/Tk, créer un environnement virtuel, installer requirements.txt et lancer RGBMerge.py. Le format Windows prévu est un ZIP à extraire puis à lancer avec RGBMerge.exe.

La croix masque la fenêtre dans la zone de notification. Le menu de l’icône permet de rouvrir ou quitter. Le script set_startup.ps1 du paquet Windows ajoute un raccourci facultatif. L’option -Disable retire le raccourci.

## Réglages et migration

**Migration depuis NoxxRGB v1.0.0.** Quittez l’ancienne application. Au lancement, RGBMerge copie la configuration et le dernier état depuis %LOCALAPPDATA%\NoxxRGB si les fichiers correspondants sont absents. Les originaux et les journaux restent en place. RGBMERGE_DATA_DIR est prioritaire sur NOXXRGB_DATA_DIR. Pour un profil personnalisé, seul le dossier choisi est consulté. Désactivez l’ancien raccourci de démarrage avant d’activer le nouveau. Le firmware installé reste compatible sans flash.

Le dossier %LOCALAPPDATA%\RGBMerge contient configuration, état et journaux rotatifs. RGBMERGE_DATA_DIR permet d’isoler un profil. Copier RGBMerge_config.example.json sous le nom RGBMerge_config.json dans ce dossier, ou partir des réglages générés au premier lancement.

Pour reprendre une installation antérieure, copier son JSON et l’état dans ce dossier après l’avoir arrêtée. Vérifier pf360_device_contains si le profil comptait sur la sélection implicite de la carte mère. Garder en privé le port, le numéro de série USB et les réglages de touches défectueuses. Le mode Thermique CPU passe à Feu à 45 °C et revient à Arctic à 43 °C ou moins, après filtrage.

L’auto-sélection OpenRGB vise les contrôleurs annonçant Direct. extra_device_contains la limite à des fragments de nom. Le profil ASUS/PF360 s’active avec le nom de la zone et, de préférence, celui de la carte mère. Saisir arduino_port si la détection USB est ambiguë ou renseigner les VID/PID adéquats. Pour l’Uno et le sketch de référence, le profil utilise 150 WS2812B sur D6 et négocie 1 Mbaud.

## Personnaliser le repli Arduino

Lorsque l’Arduino reste alimenté sans flux du PC, il peut afficher un effet autonome de votre choix. Noël est le repli par défaut de la v1.0.0, et non une obligation. Les effets locaux intégrés sont Feu (0), Nature (1), Server Rack (2), Cyberpunk (3), Matrix (4) et Noël (7). Arctic et Thermique CPU restent calculés par le PC.

Les commandes série `M0` à `M4` et `M7` permettent de tester temporairement ces effets. Pour définir un repli permanent, modifiez le sketch comme indiqué dans le [guide de personnalisation](NOEL-UNO.md#choosing-your-own-standalone-fallback), puis recompilez et téléversez le firmware. Vous pouvez également programmer votre propre animation autonome. Ce réglage n’est pas encore proposé dans l’interface Windows et ne doit pas être confondu avec le dernier effet sélectionné sur le PC. La réception d’une trame complète rend la main au PC ; après environ deux secondes sans trame complète, le repli compilé reprend.

## Compatibilité et dépannage

La [matrice du README](../README.md#compatibility-and-limitations) distingue le matériel validé sur la référence des simulations du candidat. Les essais physiques de veille/réveil restent à faire. Le noir avant veille dépend du délai laissé par Windows. Un Uno qui reste alimenté reprend l’effet autonome faute de trames.

- Si rien ne s’allume côté PC, vérifier l’inventaire, le port SDK et le mode Direct. Cliquer sur **Reconnecter** après stabilisation des périphériques.
- Si l’Arduino manque, vérifier le port COM et fermer le moniteur série. Vérifier le brochage, le nombre et l’ordre des couleurs en cas de motif incorrect.
- Si l’Uno apparaît comme périphérique USB inconnu 03EB:2FEF, son pont ATmega16U2 est en mode DFU. Vérifier dans le Gestionnaire de périphériques que le port série de l’Uno (2341:0043 sur la carte de référence) est revenu, relancer la détection dans OpenRGB et laisser RGBMerge reprendre automatiquement le port. Lors de l’incident observé, le port est revenu au moment de la redétection et RGBMerge a repris avec ACK/CRC. Le rôle de la redétection dans le retour du port reste indéterminé. Si la carte reste en DFU, couper l’USB et toute alimentation séparée de la carte, puis rebrancher l’USB directement et vérifier à nouveau. Ce contrôle ne requiert aucun flash.
- Si le capteur CPU manque, vérifier les permissions du lecteur local. Arctic prend le relais en mode Thermique CPU.
- Pour joindre un extrait de journal, masquer les chemins personnels, adresses privées et numéros de série.

## Version 1.0.1

Cette publication fournit les sources sous [GPL-3.0-only](../LICENSE). Le portable peut être construit localement. Son ZIP s'extrait intégralement dans un dossier accessible en écriture. Lancez RGBMerge.exe. L'interpréteur est intégré. Fermez l'ancienne instance avant de réutiliser son profil ou de piloter les mêmes sorties. Pour un essai côte à côte, utilisez un dossier RGBMERGE_DATA_DIR distinct et des sorties différentes.

La validation physique de la veille, du réveil et du redémarrage reste à faire pour cette version. L'archive livre le sketch Uno sous forme de source. Avec le firmware v1.0.0 non modifié, Noël tourne directement sur l’Uno au démarrage et après environ deux secondes sans trame complète. Dès qu’une trame complète est reçue, le PC reprend la main. M0 à M4 sélectionnent un effet local temporaire. M7 revient à Noël. L’EEPROM reste intacte. Le repli permanent est personnalisable dans le firmware comme expliqué plus haut.

## Soutenir le projet

Les dons sur [Ko-fi](https://ko-fi.com/noxiousdev) soutiennent le développement et la maintenance. Ils sont facultatifs et ne donnent aucun accès exclusif au projet ni à du contenu propriétaire.
