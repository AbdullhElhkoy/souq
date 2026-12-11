import 'package:flutter_test/flutter_test.dart';
import 'package:souq_app/src/phone.dart';

void main() {
  group('normalizePhone', () {
    test('an Egyptian local number becomes E.164', () {
      expect(normalizePhone('01001234567'), '+201001234567');
    });

    test('spaces and dashes are ignored', () {
      expect(normalizePhone('0100 123 4567'), '+201001234567');
      expect(normalizePhone('+20 100-123-4567'), '+201001234567');
    });

    test('international prefixes survive', () {
      expect(normalizePhone('00201001234567'), '+201001234567');
      expect(normalizePhone('201001234567'), '+201001234567');
      expect(normalizePhone('+201001234567'), '+201001234567');
    });

    test('empty input stays empty', () {
      expect(normalizePhone(''), '');
      expect(normalizePhone('abc'), '');
    });
  });
}
