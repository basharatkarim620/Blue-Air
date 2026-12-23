package com.blueair.android

import android.app.Application

class BlueAirApplication : Application() {
    lateinit var viewModel: BlueAirViewModel
        private set

    override fun onCreate() {
        super.onCreate()
        viewModel = BlueAirViewModel(this)
    }
}
