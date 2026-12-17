import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart' hide Path;

import '../../core/data/models.dart';
import '../../shared/widgets.dart';
import 'bus_map.dart';

/// The stops a trip passes, numbered and joined in order. Shown to the driver only while the trip
/// is running (ADR-0067): before and after, the route is a list, not a map to wander.
class RouteMap extends StatelessWidget {
  final List<Stop> stops;
  final MapTileSource? tiles;
  final double height;
  const RouteMap({super.key, required this.stops, this.tiles, this.height = 260});

  @override
  Widget build(BuildContext context) {
    final ordered = [...stops]..sort((a, b) => (a.sequenceNo ?? 0).compareTo(b.sequenceNo ?? 0));
    if (ordered.isEmpty) return const SizedBox.shrink();
    final points = [for (final s in ordered) LatLng(s.latitude, s.longitude)];
    final source = tiles ?? DynamicMapTileSource.defaultSource;
    return ClipRRect(
      borderRadius: BorderRadius.circular(20),
      child: SizedBox(
        height: height,
        child: FlutterMap(
          options: MapOptions(
            initialCameraFit: points.length > 1
                ? CameraFit.coordinates(
                    coordinates: points,
                    padding: const EdgeInsets.all(40),
                    maxZoom: 16,
                  )
                : null,
            initialCenter: points.first,
            initialZoom: 15,
            minZoom: 5,
            maxZoom: 18,
            interactionOptions: const InteractionOptions(
              flags: InteractiveFlag.all & ~InteractiveFlag.rotate,
            ),
          ),
          children: [
            TileLayer(
              urlTemplate: source.urlTemplate,
              userAgentPackageName: 'so.raad.mobile',
              maxNativeZoom: 18,
            ),
            PolylineLayer(
              polylines: [
                Polyline(points: points, strokeWidth: 4, color: RaadColors.blue.withValues(alpha: 0.7)),
              ],
            ),
            MarkerLayer(
              markers: [
                for (var i = 0; i < ordered.length; i++)
                  Marker(
                    point: points[i],
                    width: 34,
                    height: 34,
                    child: Container(
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                        color: i == 0
                            ? RaadColors.green
                            : i == ordered.length - 1
                                ? RaadColors.red
                                : RaadColors.blue,
                        shape: BoxShape.circle,
                        border: Border.all(color: Colors.white, width: 2),
                      ),
                      child: Text(
                        '${ordered[i].sequenceNo ?? i + 1}',
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 12,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                  ),
              ],
            ),
            Align(
              alignment: Alignment.bottomRight,
              child: Container(
                margin: const EdgeInsets.all(4),
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                color: Colors.white70,
                child: Text(source.attribution, style: const TextStyle(fontSize: 10)),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
