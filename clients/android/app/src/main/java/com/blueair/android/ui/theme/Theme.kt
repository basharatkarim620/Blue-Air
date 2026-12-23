package com.blueair.android.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

object BlueAirColors {
    val ObsidianBg = Color(0xFF0B1020)
    val ObsidianSurface = Color(0xFF131B2E)
    val ObsidianElevated = Color(0xFF1B2640)
    val ObsidianBorder = Color(0xFF283554)
    val SkyAccent = Color(0xFF38BDF8)
    val SkySoft = Color(0xFFBAE6FD)
    val StopRed = Color(0xFFEF4444)
    val StopRedDark = Color(0xFF7F1D1D)
    val EmeraldOk = Color(0xFF22C55E)
    val AmberWarn = Color(0xFFF59E0B)
    val TextPrimary = Color(0xFFF1F5F9)
    val TextSecondary = Color(0xFF94A3B8)
}

private val BlueAirDarkColorScheme = darkColorScheme(
    primary = BlueAirColors.SkyAccent,
    onPrimary = BlueAirColors.ObsidianBg,
    primaryContainer = Color(0xFF0C4A6E),
    onPrimaryContainer = BlueAirColors.SkySoft,
    secondary = Color(0xFF60A5FA),
    onSecondary = BlueAirColors.ObsidianBg,
    background = BlueAirColors.ObsidianBg,
    onBackground = BlueAirColors.TextPrimary,
    surface = BlueAirColors.ObsidianSurface,
    onSurface = BlueAirColors.TextPrimary,
    surfaceVariant = BlueAirColors.ObsidianElevated,
    onSurfaceVariant = BlueAirColors.TextSecondary,
    outline = BlueAirColors.ObsidianBorder,
    error = BlueAirColors.StopRed,
    onError = Color.White,
)

private val BlueAirTypography = Typography(
    titleLarge = TextStyle(
        fontSize = 20.sp,
        fontWeight = FontWeight.Bold,
        color = BlueAirColors.TextPrimary,
    ),
    titleMedium = TextStyle(
        fontSize = 16.sp,
        fontWeight = FontWeight.SemiBold,
        color = BlueAirColors.TextPrimary,
    ),
    bodyMedium = TextStyle(
        fontSize = 14.sp,
        color = BlueAirColors.TextPrimary,
    ),
    bodySmall = TextStyle(
        fontSize = 12.sp,
        color = BlueAirColors.TextSecondary,
    ),
)

@Composable
fun BlueAirTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = BlueAirDarkColorScheme,
        typography = BlueAirTypography,
        content = content,
    )
}
