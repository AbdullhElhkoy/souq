/// Turns what the buyer typed into the E.164 form the API expects.
///
/// "01001234567" -> "+201001234567" (Egypt), "00201001234567" -> "+201001234567",
/// anything already starting with "+" is left alone.
String normalizePhone(String input) {
  final digits = input.replaceAll(RegExp(r'[^0-9+]'), '');
  if (digits.isEmpty) return '';
  if (digits.startsWith('+')) return digits;
  if (digits.startsWith('00')) return '+${digits.substring(2)}';
  if (digits.startsWith('0') && digits.length == 11) {
    return '+20${digits.substring(1)}';
  }
  if (digits.startsWith('20') && digits.length == 12) return '+$digits';
  return digits;
}
